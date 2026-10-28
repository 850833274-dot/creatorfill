import re
from decimal import Decimal


def followers(text, wan=False):
    """Convert displayed precision only; never infer hidden exact values or ranges."""
    found = re.fullmatch(r'\s*([\d,]+(?:\.\d+)?)\s*(万|亿)?\s*', text)
    if not found:
        return None
    value = Decimal(found[1].replace(',', '')) * {'万': 10000, '亿': 100000000, None: 1}[found[2]]
    if wan:
        return float(value / 10000)
    return int(value) if value == value.to_integral_value() else float(value)
