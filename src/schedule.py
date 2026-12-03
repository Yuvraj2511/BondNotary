"""Coupon schedule generation with backward stepping, stubs, and Modified Following roll."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal

from src.day_count import year_fraction
from src.models import BondTermSheet, CashFlow, configure_decimal_context


def is_business_day(d: date, holidays: frozenset[date] = frozenset()) -> bool:
    """Return True if d is Monday-Friday and not in the injectable holiday set."""
    return d.weekday() < 5 and d not in holidays


def adjust_modified_following(
    d: date,
    holidays: frozenset[date] = frozenset(),
) -> date:
    """Adjust a date using the Modified Following business-day convention.

    Rolls forward until a business day is found; if that crosses a calendar month
    boundary, rolls backward from the original date instead.
    """
    if is_business_day(d, holidays):
        return d

    fwd = d + timedelta(days=1)
    while not is_business_day(fwd, holidays):
        fwd += timedelta(days=1)

    if fwd.month == d.month:
        return fwd

    bwd = d - timedelta(days=1)
    while not is_business_day(bwd, holidays):
        bwd -= timedelta(days=1)
    return bwd


def _subtract_months(d: date, months: int, anchor_day: int) -> date:
    """Subtract an integer number of months, preserving anchor_day clamped to month end."""
    total_months = d.year * 12 + (d.month - 1) - months
    year, month_zero = divmod(total_months, 12)
    month = month_zero + 1
    max_day = calendar.monthrange(year, month)[1]
    day = min(anchor_day, max_day)
    return date(year, month, day)


def generate_schedule(term_sheet: BondTermSheet) -> tuple[CashFlow, ...]:
    """Generate the normalized cash-flow schedule backward from maturity.

    Supports fixed-rate bullet, zero-coupon, and amortizing bonds with short/long
    first or last stubs and Modified Following business-day adjustment.
    """
    configure_decimal_context()
    holiday_set = frozenset(term_sheet.holidays)

    if term_sheet.bond_type == "zero_coupon":
        pay_date = adjust_modified_following(term_sheet.maturity_date, holiday_set)
        if pay_date <= term_sheet.issue_date:
            pay_date = term_sheet.maturity_date
        yf = year_fraction(term_sheet.issue_date, pay_date, term_sheet.day_count)
        return (
            CashFlow(
                payment_date=pay_date,
                accrual_start=term_sheet.issue_date,
                accrual_end=pay_date,
                coupon_amount=Decimal(0),
                principal_amount=term_sheet.face_value,
                total_amount=term_sheet.face_value,
                period_fraction=yf,
                is_stub=False,
            ),
        )

    months_step = 12 // term_sheet.frequency
    issue = term_sheet.issue_date
    maturity = term_sheet.maturity_date
    first_cpn = term_sheet.first_coupon_date
    penult_cpn = term_sheet.penultimate_coupon_date

    # Build unadjusted boundary dates backward from maturity
    unadjusted_dates: list[date] = [maturity]
    stub_flags: dict[date, bool] = {}

    if penult_cpn is not None:
        unadjusted_dates.append(penult_cpn)
        expected_prev = _subtract_months(maturity, months_step, maturity.day)
        stub_flags[maturity] = penult_cpn != expected_prev
        curr = penult_cpn
        anchor_day = penult_cpn.day
    else:
        curr = maturity
        anchor_day = maturity.day

    lower_bound = first_cpn if first_cpn is not None else issue
    step_count = 1
    base_anchor = curr
    while True:
        prev_date = _subtract_months(base_anchor, months_step * step_count, anchor_day)
        if prev_date <= lower_bound:
            break
        unadjusted_dates.append(prev_date)
        step_count += 1

    if first_cpn is not None:
        if first_cpn not in unadjusted_dates:
            unadjusted_dates.append(first_cpn)
        expected_issue = _subtract_months(first_cpn, months_step, first_cpn.day)
        stub_flags[first_cpn] = issue != expected_issue
    else:
        # Check if the earliest generated coupon date has an irregular first stub to issue
        earliest_cpn = unadjusted_dates[-1]
        expected_prev = _subtract_months(earliest_cpn, months_step, anchor_day)
        if expected_prev != issue:
            stub_flags[earliest_cpn] = True

    unadjusted_dates.append(issue)
    unadjusted_dates.reverse()

    # Adjust coupon payment dates (issue date itself is not adjusted)
    adjusted_boundaries: list[date] = [issue]
    raw_boundaries: list[date] = [issue]
    for raw_d in unadjusted_dates[1:]:
        adj_d = adjust_modified_following(raw_d, holiday_set)
        if adj_d <= adjusted_boundaries[-1]:
            adj_d = raw_d
        if adj_d <= adjusted_boundaries[-1]:
            continue
        adjusted_boundaries.append(adj_d)
        raw_boundaries.append(raw_d)

    num_periods = len(adjusted_boundaries) - 1
    if num_periods <= 0:
        raise ValueError("Generated schedule has no coupon periods")

    if term_sheet.amortization_schedule is not None:
        if len(term_sheet.amortization_schedule) != num_periods:
            raise ValueError(
                f"amortization_schedule length ({len(term_sheet.amortization_schedule)}) "
                f"must equal number of coupon periods ({num_periods})"
            )
        amort_fracs = term_sheet.amortization_schedule
    else:
        amort_fracs = tuple(
            Decimal(1) if i == num_periods - 1 else Decimal(0)
            for i in range(num_periods)
        )

    freq_dec = Decimal(term_sheet.frequency)
    remaining_principal = term_sheet.face_value
    cash_flows: list[CashFlow] = []

    for i in range(num_periods):
        accrual_start = adjusted_boundaries[i]
        accrual_end = adjusted_boundaries[i + 1]
        raw_end = raw_boundaries[i + 1]
        is_stub = stub_flags.get(raw_end, False)
        yf = year_fraction(accrual_start, accrual_end, term_sheet.day_count)

        if is_stub:
            coupon_amt = remaining_principal * term_sheet.coupon_rate * yf
        else:
            coupon_amt = remaining_principal * term_sheet.coupon_rate / freq_dec

        principal_amt = term_sheet.face_value * amort_fracs[i]
        total_amt = coupon_amt + principal_amt

        cash_flows.append(
            CashFlow(
                payment_date=accrual_end,
                accrual_start=accrual_start,
                accrual_end=accrual_end,
                coupon_amount=coupon_amt,
                principal_amount=principal_amt,
                total_amount=total_amt,
                period_fraction=yf,
                is_stub=is_stub,
            )
        )
        remaining_principal -= principal_amt

    return tuple(cash_flows)
