"""Polish number display. Form fields keep plain "1250.50" values for parsing."""

from decimal import ROUND_HALF_UP, Decimal


NO_BREAK_SPACE = "\u00a0"  # keeps "1 250,50" on one line


def pln(value, sign=False):
    """1250.5 -> "1 250,50"; sign=True adds "+" to positive amounts."""
    amount = Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    text = format(amount, "+,.2f" if sign else ",.2f")
    return text.replace(",", NO_BREAK_SPACE).replace(".", ",")


def decimal_comma(value, places=1, sign=False):
    """12.34 -> "12,3": percentages and sizes with a Polish decimal comma."""
    return format(value or 0, f"{'+' if sign else ''}.{places}f").replace(".", ",")
