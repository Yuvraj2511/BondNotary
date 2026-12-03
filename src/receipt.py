"""Cryptographic receipt generation, canonical JSON serialization, Merkle tree, and verification."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Any, Sequence

from src.engine import price_from_price, price_from_yield
from src.models import (
    DECIMAL_PREC,
    DECIMAL_ROUNDING,
    BondTermSheet,
    CashFlow,
    PricingResult,
    Receipt,
    canonical_decimal_str,
    configure_decimal_context,
)
from src.schedule import generate_schedule


def serialize_term_sheet(ts: BondTermSheet) -> dict[str, Any]:
    """Serialize a BondTermSheet into canonical JSON-compatible primitives."""
    return {
        "amortization_schedule": (
            [canonical_decimal_str(x) for x in ts.amortization_schedule]
            if ts.amortization_schedule is not None
            else None
        ),
        "beta": canonical_decimal_str(ts.beta),
        "bond_id": ts.bond_id,
        "bond_type": ts.bond_type,
        "coupon_rate": canonical_decimal_str(ts.coupon_rate),
        "day_count": ts.day_count,
        "face_value": canonical_decimal_str(ts.face_value),
        "first_coupon_date": ts.first_coupon_date.isoformat() if ts.first_coupon_date else None,
        "frequency": ts.frequency,
        "holidays": [h.isoformat() for h in ts.holidays],
        "issue_date": ts.issue_date.isoformat(),
        "maturity_date": ts.maturity_date.isoformat(),
        "penultimate_coupon_date": (
            ts.penultimate_coupon_date.isoformat() if ts.penultimate_coupon_date else None
        ),
    }


def deserialize_term_sheet(data: dict[str, Any]) -> BondTermSheet:
    """Reconstruct a BondTermSheet from a serialized receipt dictionary."""
    amort = data.get("amortization_schedule")
    return BondTermSheet(
        bond_id=data["bond_id"],
        face_value=Decimal(str(data["face_value"])),
        coupon_rate=Decimal(str(data["coupon_rate"])),
        frequency=int(data["frequency"]),
        issue_date=date.fromisoformat(data["issue_date"]),
        maturity_date=date.fromisoformat(data["maturity_date"]),
        day_count=data["day_count"],
        bond_type=data["bond_type"],
        amortization_schedule=tuple(Decimal(str(x)) for x in amort) if amort is not None else None,
        beta=Decimal(str(data["beta"])),
        first_coupon_date=(
            date.fromisoformat(data["first_coupon_date"])
            if data.get("first_coupon_date") is not None
            else None
        ),
        penultimate_coupon_date=(
            date.fromisoformat(data["penultimate_coupon_date"])
            if data.get("penultimate_coupon_date") is not None
            else None
        ),
        holidays=tuple(date.fromisoformat(h) for h in data.get("holidays", ())),
    )


def serialize_cash_flows(schedule: Sequence[CashFlow]) -> tuple[dict[str, str], ...]:
    """Serialize normalized cash-flow schedule with Decimals as canonical strings."""
    return tuple(
        {
            "accrual_end": cf.accrual_end.isoformat(),
            "accrual_start": cf.accrual_start.isoformat(),
            "coupon_amount": canonical_decimal_str(cf.coupon_amount),
            "is_stub": "true" if cf.is_stub else "false",
            "payment_date": cf.payment_date.isoformat(),
            "period_fraction": canonical_decimal_str(cf.period_fraction),
            "principal_amount": canonical_decimal_str(cf.principal_amount),
            "total_amount": canonical_decimal_str(cf.total_amount),
        }
        for cf in schedule
    )


def serialize_outputs(result: PricingResult) -> dict[str, str]:
    """Serialize output-boundary-rounded PricingResult fields as strings."""
    return {
        "accrued_interest": str(result.accrued_interest),
        "clean_price": str(result.clean_price),
        "convexity": str(result.convexity),
        "dirty_price": str(result.dirty_price),
        "macaulay_duration": str(result.macaulay_duration),
        "modified_duration": str(result.modified_duration),
        "price_elasticity": str(result.price_elasticity),
        "ytm": str(result.ytm),
    }


def canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    """Encode a receipt payload to deterministic canonical JSON bytes."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")


def build_receipt(
    term_sheet: BondTermSheet,
    settlement_date: date,
    input_mode: str,
    input_value: Decimal,
    result: PricingResult,
    schedule: tuple[CashFlow, ...] | None = None,
) -> Receipt:
    """Create a tamper-evident Receipt with SHA-256 over canonical JSON."""
    configure_decimal_context()
    if schedule is None:
        schedule = generate_schedule(term_sheet)

    ts_dict = serialize_term_sheet(term_sheet)
    ctx_dict = {"prec": DECIMAL_PREC, "rounding": DECIMAL_ROUNDING}
    cf_tuple = serialize_cash_flows(schedule)
    out_dict = serialize_outputs(result)

    payload: dict[str, Any] = {
        "bond_id": term_sheet.bond_id,
        "cash_flows": list(cf_tuple),
        "decimal_context": ctx_dict,
        "input_mode": input_mode,
        "input_value": canonical_decimal_str(input_value),
        "outputs": out_dict,
        "settlement_date": settlement_date.isoformat(),
        "term_sheet": ts_dict,
    }
    digest = hashlib.sha256(canonical_json_bytes(payload)).hexdigest()

    return Receipt(
        bond_id=term_sheet.bond_id,
        input_mode=input_mode,
        input_value=input_value,
        settlement_date=settlement_date,
        term_sheet=ts_dict,
        decimal_context=ctx_dict,
        cash_flows=cf_tuple,
        outputs=out_dict,
        receipt_hash=digest,
    )


def receipt_to_dict(receipt: Receipt) -> dict[str, Any]:
    """Convert a Receipt dataclass to a JSON-serializable dictionary."""
    return {
        "bond_id": receipt.bond_id,
        "cash_flows": list(receipt.cash_flows),
        "decimal_context": receipt.decimal_context,
        "input_mode": receipt.input_mode,
        "input_value": canonical_decimal_str(receipt.input_value),
        "outputs": receipt.outputs,
        "receipt_hash": receipt.receipt_hash,
        "settlement_date": receipt.settlement_date.isoformat(),
        "term_sheet": receipt.term_sheet,
    }


def receipt_to_json(receipt: Receipt, indent: int | None = 2) -> str:
    """Serialize a Receipt to JSON text."""
    return json.dumps(receipt_to_dict(receipt), sort_keys=True, indent=indent)


def compute_merkle_root(receipts: Sequence[Receipt]) -> str:
    """Compute a deterministic binary SHA-256 Merkle root over receipts in input order."""
    if not receipts:
        return hashlib.sha256(b"").hexdigest()

    nodes: list[bytes] = [bytes.fromhex(r.receipt_hash) for r in receipts]
    while len(nodes) > 1:
        if len(nodes) % 2 == 1:
            nodes.append(nodes[-1])
        next_level: list[bytes] = []
        for i in range(0, len(nodes), 2):
            next_level.append(hashlib.sha256(nodes[i] + nodes[i + 1]).digest())
        nodes = next_level
    return nodes[0].hex()


def verify_receipt(receipt_input: Receipt | dict[str, Any] | str) -> tuple[bool, str]:
    """Independently re-price from receipt inputs and confirm SHA-256 hash matches."""
    configure_decimal_context()
    try:
        if isinstance(receipt_input, Receipt):
            data = receipt_to_dict(receipt_input)
        elif isinstance(receipt_input, str):
            data = json.loads(receipt_input)
        elif isinstance(receipt_input, dict):
            data = receipt_input
        else:
            return False, f"Unsupported receipt input type: {type(receipt_input).__name__}"

        ctx = data.get("decimal_context", {})
        if ctx.get("prec") != DECIMAL_PREC or ctx.get("rounding") != DECIMAL_ROUNDING:
            return False, f"Invalid decimal_context: {ctx}"

        term_sheet = deserialize_term_sheet(data["term_sheet"])
        settlement_date = date.fromisoformat(data["settlement_date"])
        input_mode = data["input_mode"]
        input_value = Decimal(str(data["input_value"]))

        schedule = generate_schedule(term_sheet)
        if input_mode == "yield":
            re_result = price_from_yield(
                term_sheet, settlement_date, input_value, schedule=schedule
            )
        elif input_mode in ("clean_price", "dirty_price", "price"):
            p_type = "dirty" if input_mode == "dirty_price" else "clean"
            re_result = price_from_price(
                term_sheet, settlement_date, input_value, price_type=p_type, schedule=schedule
            )
        else:
            return False, f"Unknown input_mode: {input_mode!r}"

        expected_receipt = build_receipt(
            term_sheet=term_sheet,
            settlement_date=settlement_date,
            input_mode=input_mode,
            input_value=input_value,
            result=re_result,
            schedule=schedule,
        )

        if list(expected_receipt.cash_flows) != list(data.get("cash_flows", [])):
            return False, "Cash-flow schedule mismatch against recomputed schedule"
        if expected_receipt.outputs != data.get("outputs"):
            return False, "Pricing outputs mismatch against recomputed outputs"
        if expected_receipt.receipt_hash != data.get("receipt_hash"):
            return False, (
                f"Receipt hash mismatch: expected {expected_receipt.receipt_hash}, "
                f"got {data.get('receipt_hash')}"
            )
        return True, "OK"
    except Exception as exc:  # noqa: BLE001
        return False, f"Verification error: {exc}"
