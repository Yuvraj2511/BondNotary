"""Edge-case and adversarial validation tests for BondNotary."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from src.day_count import year_fraction
from src.engine import price_from_price, price_from_yield, solve_yield_from_price
from src.models import BondTermSheet, configure_decimal_context
from src.receipt import build_receipt, verify_receipt
from src.sample_data import generate_bond_dataset, get_edge_case_bonds
from src.schedule import adjust_modified_following, generate_schedule


@pytest.fixture(autouse=True)
def _decimal_ctx() -> None:
    configure_decimal_context()


def test_all_edge_case_bonds_price_and_verify() -> None:
    """Every hand-written edge-case bond prices cleanly and passes receipt verification."""
    for ts, settle, ytm in get_edge_case_bonds():
        sched = generate_schedule(ts)
        res = price_from_yield(ts, settle, ytm, schedule=sched)
        rec = build_receipt(ts, settle, "yield", ytm, res, schedule=sched)
        ok, msg = verify_receipt(rec)
        assert ok, f"Verification failed for {ts.bond_id}: {msg}"
        assert res.dirty_price - res.clean_price == res.accrued_interest


def test_maturity_equals_settlement() -> None:
    """Settlement on maturity date returns zero remaining dirty/clean/accrued."""
    ts = BondTermSheet(
        bond_id="MAT-EQ-SETTLE",
        face_value=Decimal("100"),
        coupon_rate=Decimal("0.05"),
        frequency=2,
        issue_date=date(2022, 5, 16),
        maturity_date=date(2025, 5, 15),
        day_count="ACT/365F",
    )
    res = price_from_yield(ts, date(2025, 5, 15), Decimal("0.05"))
    assert res.dirty_price == Decimal("0.000000")
    assert res.clean_price == Decimal("0.000000")
    assert res.accrued_interest == Decimal("0.000000")


def test_zero_percent_coupon_and_zero_coupon_bond() -> None:
    """0% coupon fixed bond and zero-coupon bond price below par at positive yield."""
    ts_fixed_0 = BondTermSheet(
        bond_id="ZERO-PCT-FIXED",
        face_value=Decimal("100"),
        coupon_rate=Decimal("0"),
        frequency=2,
        issue_date=date(2024, 1, 15),
        maturity_date=date(2026, 1, 15),
        day_count="30/360 US",
    )
    res_f = price_from_yield(ts_fixed_0, date(2025, 1, 15), Decimal("0.05"))
    assert res_f.accrued_interest == Decimal("0.000000")
    assert res_f.clean_price < Decimal("100")

    ts_zcb = BondTermSheet(
        bond_id="ZCB-1",
        face_value=Decimal("100"),
        coupon_rate=Decimal("0"),
        frequency=1,
        issue_date=date(2024, 1, 15),
        maturity_date=date(2026, 1, 15),
        day_count="ACT/365F",
        bond_type="zero_coupon",
    )
    res_z = price_from_yield(ts_zcb, date(2025, 1, 15), Decimal("0.05"))
    expected = (Decimal("100") / Decimal("1.05")).quantize(Decimal("0.000001"))
    assert res_z.dirty_price == expected


def test_negative_yield_prices_above_par() -> None:
    """Negative yields produce dirty prices above sum of undiscounted cash flows."""
    ts = BondTermSheet(
        bond_id="NEG-YIELD",
        face_value=Decimal("100"),
        coupon_rate=Decimal("0.02"),
        frequency=1,
        issue_date=date(2023, 1, 15),
        maturity_date=date(2026, 1, 15),
        day_count="ACT/ACT ISDA",
    )
    res = price_from_yield(ts, date(2025, 1, 15), Decimal("-0.02"))
    assert res.clean_price > Decimal("104")
    solved = solve_yield_from_price(
        ts, date(2025, 1, 15), res.exact_dirty_price, price_type="dirty"
    )
    assert abs(solved - Decimal("-0.02")) < Decimal("1e-10")


def test_leap_year_act_act_isda_and_feb29() -> None:
    """ACT/ACT ISDA splits across Jan 1 leap/non-leap boundaries."""
    yf = year_fraction(date(2023, 7, 1), date(2024, 7, 1), "ACT/ACT ISDA")
    expected = Decimal(184) / Decimal(365) + Decimal(182) / Decimal(366)
    assert yf == expected

    ts = BondTermSheet(
        bond_id="FEB29-MAT",
        face_value=Decimal("100"),
        coupon_rate=Decimal("0.05"),
        frequency=1,
        issue_date=date(2024, 2, 29),
        maturity_date=date(2028, 2, 29),
        day_count="ACT/ACT ISDA",
    )
    sched = generate_schedule(ts)
    assert len(sched) == 4
    assert sched[-1].payment_date == date(2028, 2, 29)


def test_short_and_long_stubs() -> None:
    """Short/long first and last stubs produce expected stub flags and pro-rata coupons."""
    ts_short_first = BondTermSheet(
        bond_id="SHORT-FIRST",
        face_value=Decimal("100"),
        coupon_rate=Decimal("0.06"),
        frequency=2,
        issue_date=date(2024, 4, 17),
        maturity_date=date(2026, 6, 17),
        day_count="30/360 US",
        first_coupon_date=date(2024, 6, 17),
    )
    sched_sf = generate_schedule(ts_short_first)
    assert sched_sf[0].is_stub is True
    assert sched_sf[0].coupon_amount == Decimal("1")  # 2/12 * 6% * 100 = 1.00

    ts_long_last = BondTermSheet(
        bond_id="LONG-LAST",
        face_value=Decimal("100"),
        coupon_rate=Decimal("0.06"),
        frequency=2,
        issue_date=date(2024, 6, 15),
        maturity_date=date(2026, 9, 15),
        day_count="30/360 US",
        penultimate_coupon_date=date(2025, 12, 15),
    )
    sched_ll = generate_schedule(ts_long_last)
    assert sched_ll[-1].is_stub is True
    assert sched_ll[-1].coupon_amount == Decimal("4.5")  # 9/12 * 6% * 100 = 4.50


def test_modified_following_crossing_month_end() -> None:
    """Saturday Jan 31 2026 rolls backward to Friday Jan 30 2026 (not Feb 2)."""
    adjusted = adjust_modified_following(date(2026, 1, 31))
    assert adjusted == date(2026, 1, 30)

    # Sunday May 31 2026 rolls backward to Friday May 29 2026
    adjusted_sun = adjust_modified_following(date(2026, 5, 31))
    assert adjusted_sun == date(2026, 5, 29)

    # Injectable holiday on Friday Jan 30 forces roll to Thursday Jan 29
    adjusted_hol = adjust_modified_following(
        date(2026, 1, 31), holidays=frozenset({date(2026, 1, 30)})
    )
    assert adjusted_hol == date(2026, 1, 29)


def test_tiny_and_huge_yields_and_single_coupon() -> None:
    """Tiny (1e-6) and huge (800%) yields round-trip accurately, including bisection fallback."""
    ts = BondTermSheet(
        bond_id="SINGLE-CPN-EXTREME",
        face_value=Decimal("100"),
        coupon_rate=Decimal("0.05"),
        frequency=2,
        issue_date=date(2024, 6, 15),
        maturity_date=date(2025, 6, 15),
        day_count="ACT/365F",
    )
    settle = date(2025, 1, 15)

    for y in (Decimal("0.000001"), Decimal("-0.90"), Decimal("8.0")):
        res = price_from_yield(ts, settle, y)
        solved = solve_yield_from_price(ts, settle, res.exact_dirty_price, price_type="dirty")
        assert abs(solved - y) < Decimal("1e-10")


def test_clean_price_to_yield_and_elasticity() -> None:
    """Solving from clean price recovers yield and negative price elasticity."""
    ts = BondTermSheet(
        bond_id="CLEAN-SOLVE",
        face_value=Decimal("100"),
        coupon_rate=Decimal("0.05"),
        frequency=2,
        issue_date=date(2023, 1, 15),
        maturity_date=date(2028, 1, 15),
        day_count="30/360 US",
        beta=Decimal("25"),
    )
    res = price_from_price(ts, date(2025, 4, 1), Decimal("98.50"), price_type="clean")
    assert res.clean_price == Decimal("98.500000")
    assert res.price_elasticity < Decimal(0)


def test_invalid_inputs_raise_clear_errors() -> None:
    """Invalid term sheets and pricing inputs raise clear TypeError/ValueError."""
    with pytest.raises(TypeError, match="Decimal"):
        BondTermSheet(
            bond_id="BAD-FLOAT",
            face_value=100.0,  # type: ignore[arg-type]
            coupon_rate=Decimal("0.05"),
            frequency=2,
            issue_date=date(2024, 1, 1),
            maturity_date=date(2026, 1, 1),
            day_count="30/360 US",
        )

    with pytest.raises(ValueError, match="maturity_date"):
        BondTermSheet(
            bond_id="BAD-DATES",
            face_value=Decimal("100"),
            coupon_rate=Decimal("0.05"),
            frequency=2,
            issue_date=date(2026, 1, 1),
            maturity_date=date(2025, 1, 1),
            day_count="30/360 US",
        )

    with pytest.raises(ValueError, match="frequency"):
        BondTermSheet(
            bond_id="BAD-FREQ",
            face_value=Decimal("100"),
            coupon_rate=Decimal("0.05"),
            frequency=12,
            issue_date=date(2024, 1, 1),
            maturity_date=date(2026, 1, 1),
            day_count="30/360 US",
        )

    with pytest.raises(ValueError, match="day_count"):
        BondTermSheet(
            bond_id="BAD-DC",
            face_value=Decimal("100"),
            coupon_rate=Decimal("0.05"),
            frequency=2,
            issue_date=date(2024, 1, 1),
            maturity_date=date(2026, 1, 1),
            day_count="INVALID/DC",
        )

    with pytest.raises(ValueError, match="amortization_schedule"):
        BondTermSheet(
            bond_id="BAD-AMORT",
            face_value=Decimal("100"),
            coupon_rate=Decimal("0.05"),
            frequency=2,
            issue_date=date(2024, 1, 1),
            maturity_date=date(2026, 1, 1),
            day_count="30/360 US",
            bond_type="amortizing",
            amortization_schedule=(Decimal("0.5"), Decimal("0.2")),
        )


def test_different_seeds_produce_different_datasets() -> None:
    """Sample generator produces distinct synthetic portfolios for different seeds."""
    d1 = generate_bond_dataset(count=100, seed=1)
    d2 = generate_bond_dataset(count=100, seed=2)
    ids1 = [ts.bond_id for ts, _, _ in d1]
    ids2 = [ts.bond_id for ts, _, _ in d2]
    assert ids1 != ids2
