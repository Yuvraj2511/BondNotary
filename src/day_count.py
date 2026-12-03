"""Fixed-point day-count conventions using pure Decimal arithmetic.

Supported conventions:
- ``30/360 US``: SIFMA/ISDA US 30/360 Bond Basis with end-of-February adjustments.
- ``ACT/365F``: Actual calendar days divided by 365 (Fixed).
- ``ACT/360``: Actual calendar days divided by 360.
- ``ACT/ACT ISDA``: Actual days in each calendar year divided by 365 (non-leap) or 366 (leap),
  split at January 1 year boundaries.
- ``EXACT``: Actual calendar days divided by 365.25 (exact Julian year in Decimal).
"""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal

from src.models import VALID_DAY_COUNTS, configure_decimal_context

_D360 = Decimal(360)
_D365 = Decimal(365)
_D366 = Decimal(366)
_D365_25 = Decimal("365.25")
_D30 = Decimal(30)


def _is_last_day_of_feb(d: date) -> bool:
    if d.month != 2:
        return False
    return d.day == (29 if calendar.isleap(d.year) else 28)


def day_count_days_30_360_us(start_date: date, end_date: date) -> int:
    """Compute day count under 30/360 US (SIFMA/ISDA) rules."""
    if end_date < start_date:
        raise ValueError("end_date must be >= start_date")
    if start_date == end_date:
        return 0

    y1, m1, d1 = start_date.year, start_date.month, start_date.day
    y2, m2, d2 = end_date.year, end_date.month, end_date.day

    d1_last_feb = _is_last_day_of_feb(start_date)
    d2_last_feb = _is_last_day_of_feb(end_date)

    if d1_last_feb and d2_last_feb:
        d2 = 30
    if d1_last_feb:
        d1 = 30
    if d2 == 31 and d1 >= 30:
        d2 = 30
    if d1 == 31:
        d1 = 30

    return 360 * (y2 - y1) + 30 * (m2 - m1) + (d2 - d1)


def year_fraction(start_date: date, end_date: date, convention: str) -> Decimal:
    """Compute the exact Decimal year fraction between start_date and end_date."""
    configure_decimal_context()
    if convention not in VALID_DAY_COUNTS:
        raise ValueError(f"Unsupported day-count convention: {convention!r}")
    if end_date < start_date:
        raise ValueError(f"end_date ({end_date}) cannot precede start_date ({start_date})")
    if start_date == end_date:
        return Decimal(0)

    if convention == "30/360 US":
        return Decimal(day_count_days_30_360_us(start_date, end_date)) / _D360

    actual_days = (end_date - start_date).days

    if convention == "ACT/365F":
        return Decimal(actual_days) / _D365

    if convention == "ACT/360":
        return Decimal(actual_days) / _D360

    if convention == "EXACT":
        return Decimal(actual_days) / _D365_25

    # ACT/ACT ISDA: split interval at Jan 1 boundaries
    total = Decimal(0)
    for year in range(start_date.year, end_date.year + 1):
        seg_start = max(start_date, date(year, 1, 1))
        seg_end = min(end_date, date(year + 1, 1, 1))
        if seg_end > seg_start:
            seg_days = Decimal((seg_end - seg_start).days)
            denom = _D366 if calendar.isleap(year) else _D365
            total += seg_days / denom
    return total


def period_ratios(
    accrual_start: date,
    settlement_date: date,
    accrual_end: date,
    convention: str,
) -> tuple[Decimal, Decimal]:
    """Return (w, accrued_fraction) for settlement_date inside [accrual_start, accrual_end].

    w = remaining fraction of the coupon period from settlement_date to accrual_end.
    accrued_fraction = elapsed fraction from accrual_start to settlement_date.
    Guarantees w + accrued_fraction == 1 in Decimal for additive day-count bases.
    """
    configure_decimal_context()
    if not (accrual_start <= settlement_date <= accrual_end):
        raise ValueError(
            f"settlement_date ({settlement_date}) must lie in [{accrual_start}, {accrual_end}]"
        )
    if accrual_start == accrual_end:
        return Decimal(0), Decimal(0)

    total_yf = year_fraction(accrual_start, accrual_end, convention)
    if total_yf == Decimal(0):
        return Decimal(0), Decimal(0)

    if settlement_date == accrual_start:
        return Decimal(1), Decimal(0)
    if settlement_date == accrual_end:
        return Decimal(0), Decimal(1)

    accrued_yf = year_fraction(accrual_start, settlement_date, convention)
    rem_yf = year_fraction(settlement_date, accrual_end, convention)
    return rem_yf / total_yf, accrued_yf / total_yf
