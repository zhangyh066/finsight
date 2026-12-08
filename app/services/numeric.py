from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def decimal_value(value) -> Decimal:
    if value is None or isinstance(value, bool):
        raise InvalidOperation
    return Decimal(str(value).replace(",", ""))


def normalize_numeric(value, unit) -> tuple[Decimal, str, int] | None:
    try:
        original = decimal_value(value)
    except (InvalidOperation, TypeError, ValueError):
        return None
    normalized_unit = unit or ""
    if normalized_unit in {"元", "千元", "万元", "亿元"}:
        factors = {
            "元": (Decimal("1"), 0),
            "千元": (Decimal("1000"), 3),
            "万元": (Decimal("10000"), 4),
            "亿元": (Decimal("100000000"), 8),
        }
        factor, exponent = factors[normalized_unit]
        return original * factor, "元", original.as_tuple().exponent + exponent
    if normalized_unit in {"%", "％"}:
        return original / Decimal("100"), "ratio", original.as_tuple().exponent - 2
    return original, normalized_unit, original.as_tuple().exponent


def rounding_match(
    left: Decimal,
    left_precision: int,
    right: Decimal,
    right_precision: int,
) -> bool:
    precision = max(left_precision, right_precision)
    quantum = Decimal("1").scaleb(precision)
    return (
        left.quantize(quantum, rounding=ROUND_HALF_UP)
        == right.quantize(quantum, rounding=ROUND_HALF_UP)
    )
