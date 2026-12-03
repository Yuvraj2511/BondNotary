"""Fixed-point bond pricing engine, analytic risk metrics, and YTM solver.

Financial conventions:
- Street convention for fixed-rate and amortizing bonds:
    Dirty = sum_{k=0..N-1} CF_k / (1 + y / f)^(w + k)
    Accrued = coupon_per_period * accrued_fraction
    Clean = Dirty - Accrued
- Zero-coupon bonds use annual compounding:
    Dirty = Face / (1 + y)^t, with t from the configured day-count convention.
- YTM solver uses Newton-Raphson with analytic derivative (tol=1e-14, max_iter=50)
  and falls back to bisection on [-0.99, 10] if Newton leaves the bracket, diverges,
  or encounters a near-zero derivative. No Brent's method is used.
- Price Elasticity of Demand (log-linear order-book demand Q(y) = Q0 * exp(beta * (y - y0))):
    eps_d = d(ln Q) / d(ln P) = -beta / ModifiedDuration
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from src.day_count import period_ratios, year_fraction
from src.models import (
    PRICE_QUANT,
    YIELD_QUANT,
    BondTermSheet,
    CashFlow,
    PricingResult,
    configure_decimal_context,
)
from src.schedule import generate_schedule

_NEWTON_TOL = Decimal("1e-14")
_NEWTON_MAX_ITER = 50
_DERIV_MIN = Decimal("1e-18")
_BISECT_LOW = Decimal("-0.99")
_BISECT_HIGH = Decimal("10")
_BISECT_MAX_ITER = 150


def _remaining_schedule(
    schedule: tuple[CashFlow, ...],
    settlement_date: date,
) -> tuple[CashFlow, ...]:
    return tuple(cf for cf in schedule if cf.payment_date > settlement_date)


def _compute_accrued_exact(
    term_sheet: BondTermSheet,
    settlement_date: date,
    remaining: tuple[CashFlow, ...],
) -> Decimal:
    if not remaining or term_sheet.bond_type == "zero_coupon":
        return Decimal(0)
    first = remaining[0]
    _, accrued_frac = period_ratios(
        first.accrual_start,
        settlement_date,
        first.accrual_end,
        term_sheet.day_count,
    )
    return first.coupon_amount * accrued_frac


def compute_discounted_cash_flows(
    term_sheet: BondTermSheet,
    settlement_date: date,
    ytm: Decimal,
    schedule: tuple[CashFlow, ...] | None = None,
) -> tuple[Decimal, ...]:
    """Return the exact Decimal present value of each remaining cash flow."""
    configure_decimal_context()
    if schedule is None:
        schedule = generate_schedule(term_sheet)

    remaining = _remaining_schedule(schedule, settlement_date)
    if not remaining:
        return ()

    if term_sheet.bond_type == "zero_coupon":
        t = year_fraction(settlement_date, remaining[0].payment_date, term_sheet.day_count)
        base = Decimal(1) + ytm
        if base <= Decimal(0):
            raise ValueError(f"1 + ytm must be positive for zero-coupon bond, got {base}")
        return (remaining[0].total_amount * (base ** (-t)),)

    f = Decimal(term_sheet.frequency)
    rate_per_period = Decimal(1) + ytm / f
    if rate_per_period <= Decimal(0):
        raise ValueError(f"1 + ytm/f must be positive, got {rate_per_period}")

    w, _ = period_ratios(
        remaining[0].accrual_start,
        settlement_date,
        remaining[0].accrual_end,
        term_sheet.day_count,
    )
    df = rate_per_period ** (-w)
    inv_r = Decimal(1) / rate_per_period
    pvs: list[Decimal] = []
    for cf in remaining:
        pvs.append(cf.total_amount * df)
        df *= inv_r
    return tuple(pvs)


def _dirty_and_deriv(
    term_sheet: BondTermSheet,
    settlement_date: date,
    ytm: Decimal,
    remaining: tuple[CashFlow, ...],
) -> tuple[Decimal, Decimal]:
    """Compute exact (DirtyPrice, dDirtyPrice/dYield) in Decimal."""
    if not remaining:
        return Decimal(0), Decimal(0)

    if term_sheet.bond_type == "zero_coupon":
        t = year_fraction(settlement_date, remaining[0].payment_date, term_sheet.day_count)
        base = Decimal(1) + ytm
        if base <= Decimal(0):
            raise ValueError(f"1 + ytm must be positive, got {base}")
        dirty = remaining[0].total_amount * (base ** (-t))
        deriv = -t * dirty / base
        return dirty, deriv

    f = Decimal(term_sheet.frequency)
    rate_per_period = Decimal(1) + ytm / f
    if rate_per_period <= Decimal(0):
        raise ValueError(f"1 + ytm/f must be positive, got {rate_per_period}")

    w, _ = period_ratios(
        remaining[0].accrual_start,
        settlement_date,
        remaining[0].accrual_end,
        term_sheet.day_count,
    )
    df = rate_per_period ** (-w)
    inv_r = Decimal(1) / rate_per_period

    dirty = Decimal(0)
    weighted_pv = Decimal(0)
    for k, cf in enumerate(remaining):
        pv = cf.total_amount * df
        dirty += pv
        weighted_pv += (w + Decimal(k)) * pv
        df *= inv_r

    deriv = -(weighted_pv / f) * inv_r
    return dirty, deriv


def price_from_yield(
    term_sheet: BondTermSheet,
    settlement_date: date,
    ytm: Decimal,
    schedule: tuple[CashFlow, ...] | None = None,
) -> PricingResult:
    """Price a bond from its yield to maturity and compute analytic risk metrics."""
    configure_decimal_context()
    if isinstance(ytm, bool) or not isinstance(ytm, Decimal):
        raise TypeError(f"ytm must be Decimal, got {type(ytm).__name__}")
    if not ytm.is_finite():
        raise ValueError(f"ytm must be finite, got {ytm}")
    if settlement_date < term_sheet.issue_date:
        raise ValueError(
            f"settlement_date ({settlement_date}) cannot precede issue_date ({term_sheet.issue_date})"
        )

    if schedule is None:
        schedule = generate_schedule(term_sheet)

    final_date = schedule[-1].payment_date
    if settlement_date > final_date:
        raise ValueError(
            f"settlement_date ({settlement_date}) cannot be after final payment ({final_date})"
        )

    remaining = _remaining_schedule(schedule, settlement_date)
    if not remaining:
        zero_p = Decimal(0).quantize(PRICE_QUANT)
        zero_y = ytm.quantize(YIELD_QUANT)
        return PricingResult(
            bond_id=term_sheet.bond_id,
            settlement_date=settlement_date,
            clean_price=zero_p,
            dirty_price=zero_p,
            accrued_interest=zero_p,
            ytm=zero_y,
            macaulay_duration=zero_p,
            modified_duration=zero_p,
            convexity=zero_p,
            price_elasticity=zero_p,
            exact_dirty_price=Decimal(0),
            exact_accrued_interest=Decimal(0),
        )

    if term_sheet.bond_type == "zero_coupon":
        t = year_fraction(settlement_date, remaining[0].payment_date, term_sheet.day_count)
        base = Decimal(1) + ytm
        if base <= Decimal(0):
            raise ValueError(f"1 + ytm must be positive for zero-coupon bond, got {base}")
        dirty_exact = remaining[0].total_amount * (base ** (-t))
        accrued_exact = Decimal(0)
        mac_dur = t
        mod_dur = t / base
        convexity = t * (t + Decimal(1)) / (base * base)
    else:
        f = Decimal(term_sheet.frequency)
        rate_per_period = Decimal(1) + ytm / f
        if rate_per_period <= Decimal(0):
            raise ValueError(f"1 + ytm/f must be positive, got {rate_per_period}")

        w, accrued_frac = period_ratios(
            remaining[0].accrual_start,
            settlement_date,
            remaining[0].accrual_end,
            term_sheet.day_count,
        )
        accrued_exact = remaining[0].coupon_amount * accrued_frac

        df = rate_per_period ** (-w)
        inv_r = Decimal(1) / rate_per_period

        dirty_exact = Decimal(0)
        mac_num = Decimal(0)
        conv_num = Decimal(0)
        f_sq = f * f

        for k, cf in enumerate(remaining):
            pv = cf.total_amount * df
            t_k = w + Decimal(k)
            dirty_exact += pv
            mac_num += (t_k / f) * pv
            conv_num += (t_k * (t_k + Decimal(1)) / f_sq) * pv
            df *= inv_r

        if dirty_exact == Decimal(0):
            mac_dur = Decimal(0)
            mod_dur = Decimal(0)
            convexity = Decimal(0)
        else:
            mac_dur = mac_num / dirty_exact
            mod_dur = mac_dur / rate_per_period
            convexity = (conv_num * inv_r * inv_r) / dirty_exact

    elasticity = (
        -term_sheet.beta / mod_dur if mod_dur != Decimal(0) else Decimal(0)
    )

    dirty_out = dirty_exact.quantize(PRICE_QUANT)
    accrued_out = accrued_exact.quantize(PRICE_QUANT)
    clean_out = dirty_out - accrued_out

    return PricingResult(
        bond_id=term_sheet.bond_id,
        settlement_date=settlement_date,
        clean_price=clean_out,
        dirty_price=dirty_out,
        accrued_interest=accrued_out,
        ytm=ytm.quantize(YIELD_QUANT),
        macaulay_duration=mac_dur.quantize(PRICE_QUANT),
        modified_duration=mod_dur.quantize(PRICE_QUANT),
        convexity=convexity.quantize(PRICE_QUANT),
        price_elasticity=elasticity.quantize(PRICE_QUANT),
        exact_dirty_price=dirty_exact,
        exact_accrued_interest=accrued_exact,
    )


def solve_yield_from_price(
    term_sheet: BondTermSheet,
    settlement_date: date,
    target_price: Decimal,
    price_type: str = "clean",
    schedule: tuple[CashFlow, ...] | None = None,
) -> Decimal:
    """Solve for exact Decimal YTM given a clean or dirty price.

    Uses Newton-Raphson with analytic derivative (tol=1e-14, max 50 iterations),
    falling back to bisection on [-0.99, 10] if Newton diverges, leaves the bracket,
    or encounters a near-zero derivative.
    """
    configure_decimal_context()
    if isinstance(target_price, bool) or not isinstance(target_price, Decimal):
        raise TypeError(f"target_price must be Decimal, got {type(target_price).__name__}")
    if not target_price.is_finite() or target_price <= Decimal(0):
        raise ValueError(f"target_price must be positive and finite, got {target_price}")
    if price_type not in ("clean", "dirty"):
        raise ValueError(f"price_type must be 'clean' or 'dirty', got {price_type!r}")
    if settlement_date < term_sheet.issue_date:
        raise ValueError("settlement_date cannot precede issue_date")

    if schedule is None:
        schedule = generate_schedule(term_sheet)

    remaining = _remaining_schedule(schedule, settlement_date)
    if not remaining:
        raise ValueError("Cannot solve yield when no cash flows remain after settlement_date")

    accrued_exact = _compute_accrued_exact(term_sheet, settlement_date, remaining)
    target_dirty = target_price + accrued_exact if price_type == "clean" else target_price
    if target_dirty <= Decimal(0):
        raise ValueError(f"Implied dirty price must be positive, got {target_dirty}")

    # Initial guess
    y = term_sheet.coupon_rate if term_sheet.coupon_rate > Decimal(0) else Decimal("0.05")
    if y <= _BISECT_LOW or y >= _BISECT_HIGH:
        y = Decimal("0.05")

    for _ in range(_NEWTON_MAX_ITER):
        p, dp = _dirty_and_deriv(term_sheet, settlement_date, y, remaining)
        diff = p - target_dirty
        if abs(diff) <= _NEWTON_TOL:
            return y
        if abs(dp) < _DERIV_MIN:
            break
        y_next = y - diff / dp
        if y_next < _BISECT_LOW or y_next > _BISECT_HIGH:
            break
        if abs(y_next - y) <= _NEWTON_TOL:
            p_check, _ = _dirty_and_deriv(term_sheet, settlement_date, y_next, remaining)
            if abs(p_check - target_dirty) <= Decimal("1e-12"):
                return y_next
        y = y_next

    # Bisection fallback on [-0.99, 10]
    lo = _BISECT_LOW
    hi = _BISECT_HIGH
    p_lo, _ = _dirty_and_deriv(term_sheet, settlement_date, lo, remaining)
    p_hi, _ = _dirty_and_deriv(term_sheet, settlement_date, hi, remaining)

    if target_dirty > p_lo or target_dirty < p_hi:
        raise ValueError(
            f"Target dirty price {target_dirty} outside solvable yield bracket "
            f"[{_BISECT_LOW}, {_BISECT_HIGH}] (price range [{p_hi}, {p_lo}])"
        )

    for _ in range(_BISECT_MAX_ITER):
        mid = (lo + hi) / Decimal(2)
        p_mid, _ = _dirty_and_deriv(term_sheet, settlement_date, mid, remaining)
        diff = p_mid - target_dirty
        if abs(diff) <= _NEWTON_TOL or (hi - lo) <= _NEWTON_TOL:
            return mid
        if diff > Decimal(0):
            lo = mid
        else:
            hi = mid

    return (lo + hi) / Decimal(2)


def price_from_price(
    term_sheet: BondTermSheet,
    settlement_date: date,
    target_price: Decimal,
    price_type: str = "clean",
    schedule: tuple[CashFlow, ...] | None = None,
) -> PricingResult:
    """Solve YTM from a clean/dirty price and return full PricingResult."""
    configure_decimal_context()
    if schedule is None:
        schedule = generate_schedule(term_sheet)
    solved_y = solve_yield_from_price(
        term_sheet,
        settlement_date,
        target_price,
        price_type=price_type,
        schedule=schedule,
    )
    return price_from_yield(term_sheet, settlement_date, solved_y, schedule=schedule)
