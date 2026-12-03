"""Automated invariant verification suite for BondNotary."""

from __future__ import annotations

import ast
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from src.batch import run_batch
from src.engine import (
    compute_discounted_cash_flows,
    price_from_yield,
    solve_yield_from_price,
)
from src.models import (
    VALID_DAY_COUNTS,
    VALID_FREQUENCIES,
    BondTermSheet,
    configure_decimal_context,
)
from src.receipt import build_receipt, receipt_to_dict, verify_receipt
from src.sample_data import generate_bond_dataset
from src.schedule import generate_schedule


@pytest.fixture(autouse=True)
def _decimal_ctx() -> None:
    configure_decimal_context()


@pytest.mark.parametrize("freq", VALID_FREQUENCIES)
@pytest.mark.parametrize("day_count", VALID_DAY_COUNTS)
def test_par_identity_on_coupon_date(freq: int, day_count: str) -> None:
    """Coupon == YTM on a coupon date yields Clean == 100 within 1e-9."""
    ts = BondTermSheet(
        bond_id=f"PAR-{freq}-{day_count}",
        face_value=Decimal("100"),
        coupon_rate=Decimal("0.06"),
        frequency=freq,
        issue_date=date(2023, 3, 15),
        maturity_date=date(2028, 3, 15),
        day_count=day_count,
    )
    sched = generate_schedule(ts)
    # Pick a mid-life coupon date (adjusted payment_date of period 2)
    coupon_date = sched[1].payment_date
    res = price_from_yield(ts, coupon_date, Decimal("0.06"), schedule=sched)
    assert abs(res.clean_price - Decimal("100")) < Decimal("1e-9")
    assert res.accrued_interest == Decimal("0.000000")


def test_clean_dirty_identity_exact() -> None:
    """Dirty - Clean == Accrued holds exact in Decimal across generated bonds."""
    bonds = generate_bond_dataset(count=300, seed=101)
    for ts, settle, ytm in bonds:
        res = price_from_yield(ts, settle, ytm)
        assert res.dirty_price - res.clean_price == res.accrued_interest


def test_monotonicity_across_generated_bonds() -> None:
    """Strictly increasing YTM strictly decreases Dirty price for positive cash flows."""
    bonds = generate_bond_dataset(count=300, seed=202)
    delta = Decimal("0.005")
    for ts, settle, ytm in bonds:
        sched = generate_schedule(ts)
        if not any(cf.payment_date > settle for cf in sched):
            continue
        p1 = price_from_yield(ts, settle, ytm, schedule=sched)
        p2 = price_from_yield(ts, settle, ytm + delta, schedule=sched)
        assert p2.exact_dirty_price < p1.exact_dirty_price


def test_yield_price_round_trip() -> None:
    """Round-trip y -> P -> y' satisfies |y - y'| < 1e-10."""
    bonds = generate_bond_dataset(count=300, seed=303)
    for ts, settle, ytm in bonds:
        sched = generate_schedule(ts)
        if not any(cf.payment_date > settle for cf in sched):
            continue
        res = price_from_yield(ts, settle, ytm, schedule=sched)
        solved_y = solve_yield_from_price(
            ts, settle, res.exact_dirty_price, price_type="dirty", schedule=sched
        )
        assert abs(solved_y - ytm) < Decimal("1e-10"), (
            f"Round-trip failed for {ts.bond_id}: y={ytm}, solved={solved_y}"
        )


def test_determinism_100_runs_and_worker_count_invariance() -> None:
    """Same bond priced 100 times gives identical receipts; 1 vs N workers give same Merkle root."""
    ts = BondTermSheet(
        bond_id="DET-TEST-01",
        face_value=Decimal("100"),
        coupon_rate=Decimal("0.055"),
        frequency=2,
        issue_date=date(2022, 6, 15),
        maturity_date=date(2029, 6, 15),
        day_count="ACT/365F",
    )
    settle = date(2025, 1, 20)
    ytm = Decimal("0.049")

    hashes = set()
    for _ in range(100):
        res = price_from_yield(ts, settle, ytm)
        rec = build_receipt(ts, settle, "yield", ytm, res)
        hashes.add(rec.receipt_hash)
    assert len(hashes) == 1

    bonds = generate_bond_dataset(count=200, seed=77)
    b1 = run_batch(bonds, workers=1)
    b4 = run_batch(bonds, workers=4)
    assert b1.merkle_root == b4.merkle_root
    assert [r.receipt_hash for r in b1.receipts] == [r.receipt_hash for r in b4.receipts]


def test_tamper_detection_fails_verify() -> None:
    """Changing any single input digit or cash-flow value causes verify_receipt() to fail."""
    ts = BondTermSheet(
        bond_id="TAMPER-TEST-01",
        face_value=Decimal("100"),
        coupon_rate=Decimal("0.05"),
        frequency=2,
        issue_date=date(2023, 1, 15),
        maturity_date=date(2027, 1, 15),
        day_count="30/360 US",
    )
    settle = date(2025, 3, 1)
    ytm = Decimal("0.052")
    res = price_from_yield(ts, settle, ytm)
    rec = build_receipt(ts, settle, "yield", ytm, res)

    ok, _ = verify_receipt(rec)
    assert ok

    # 1. Tamper input yield by 1e-10
    d1 = receipt_to_dict(rec)
    d1["input_value"] = "0.0520000001"
    ok1, _ = verify_receipt(d1)
    assert not ok1

    # 2. Tamper cash-flow coupon_amount
    d2 = receipt_to_dict(rec)
    d2["cash_flows"][0]["coupon_amount"] = "2.51"
    ok2, _ = verify_receipt(d2)
    assert not ok2

    # 3. Tamper term sheet face_value
    d3 = receipt_to_dict(rec)
    d3["term_sheet"]["face_value"] = "101"
    ok3, _ = verify_receipt(d3)
    assert not ok3

    # 4. Tamper output clean_price
    d4 = receipt_to_dict(rec)
    d4["outputs"]["clean_price"] = "99.000000"
    ok4, _ = verify_receipt(d4)
    assert not ok4

    # 5. Tamper receipt_hash
    d5 = receipt_to_dict(rec)
    flipped = ("0" if d5["receipt_hash"][0] != "0" else "1") + d5["receipt_hash"][1:]
    d5["receipt_hash"] = flipped
    ok5, _ = verify_receipt(d5)
    assert not ok5


def test_sum_of_discounted_cash_flows_equals_dirty_exact() -> None:
    """Sum of discounted cash flows == exact Dirty price identically in Decimal."""
    bonds = generate_bond_dataset(count=200, seed=404)
    for ts, settle, ytm in bonds:
        sched = generate_schedule(ts)
        pvs = compute_discounted_cash_flows(ts, settle, ytm, schedule=sched)
        res = price_from_yield(ts, settle, ytm, schedule=sched)
        assert sum(pvs, Decimal(0)) == res.exact_dirty_price


def test_no_float_guard_in_pricing_modules() -> None:
    """Scan src/ pricing modules via AST to ensure zero float() calls and zero float literals."""
    src_dir = Path(__file__).resolve().parent.parent / "src"
    pricing_modules = [
        "models.py",
        "day_count.py",
        "schedule.py",
        "engine.py",
        "receipt.py",
        "batch.py",
        "sample_data.py",
    ]
    for mod_name in pricing_modules:
        path = src_dir / mod_name
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                pytest.fail(f"Float literal {node.value!r} found in {mod_name}:{node.lineno}")
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id == "float":
                    pytest.fail(f"float() call found in {mod_name}:{node.lineno}")
