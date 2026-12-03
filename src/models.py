"""Domain models and fixed-point Decimal context configuration for BondNotary."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_EVEN, getcontext
from typing import Any

DECIMAL_PREC: int = 40
DECIMAL_ROUNDING: str = ROUND_HALF_EVEN
PRICE_QUANT: Decimal = Decimal("0.000001")
YIELD_QUANT: Decimal = Decimal("0.0000000001")

VALID_DAY_COUNTS: tuple[str, ...] = (
    "30/360 US",
    "ACT/365F",
    "ACT/360",
    "ACT/ACT ISDA",
    "EXACT",
)
VALID_FREQUENCIES: tuple[int, ...] = (1, 2, 4)
VALID_BOND_TYPES: tuple[str, ...] = ("fixed", "zero_coupon", "amortizing")


def configure_decimal_context() -> None:
    """Configure the thread/process-local Decimal context to prec=40, ROUND_HALF_EVEN."""
    ctx = getcontext()
    ctx.prec = DECIMAL_PREC
    ctx.rounding = DECIMAL_ROUNDING


def _ensure_decimal(value: Any, field_name: str) -> Decimal:
    """Validate that a numeric field is a finite Decimal (never float)."""
    if isinstance(value, bool) or not isinstance(value, Decimal):
        raise TypeError(f"{field_name} must be a Decimal, got {type(value).__name__}")
    if not value.is_finite():
        raise ValueError(f"{field_name} must be finite, got {value}")
    return value


def canonical_decimal_str(value: Decimal) -> str:
    """Return a deterministic string representation for an unquantized Decimal."""
    if value == Decimal(0):
        return "0"
    normalized = value.normalize()
    return format(normalized, "f")


@dataclass(frozen=True)
class BondTermSheet:
    """Immutable bond term sheet specification using exact Decimal quantities."""

    bond_id: str
    face_value: Decimal
    coupon_rate: Decimal
    frequency: int
    issue_date: date
    maturity_date: date
    day_count: str
    bond_type: str = "fixed"
    amortization_schedule: tuple[Decimal, ...] | None = None
    beta: Decimal = Decimal("25")
    first_coupon_date: date | None = None
    penultimate_coupon_date: date | None = None
    holidays: tuple[date, ...] = ()

    def __post_init__(self) -> None:
        if not self.bond_id or not isinstance(self.bond_id, str):
            raise ValueError("bond_id must be a non-empty string")
        _ensure_decimal(self.face_value, "face_value")
        if self.face_value <= Decimal(0):
            raise ValueError(f"face_value must be positive, got {self.face_value}")
        _ensure_decimal(self.coupon_rate, "coupon_rate")
        if self.coupon_rate < Decimal(0):
            raise ValueError(f"coupon_rate cannot be negative, got {self.coupon_rate}")
        if self.frequency not in VALID_FREQUENCIES:
            raise ValueError(
                f"frequency must be one of {VALID_FREQUENCIES}, got {self.frequency}"
            )
        if not isinstance(self.issue_date, date) or not isinstance(self.maturity_date, date):
            raise TypeError("issue_date and maturity_date must be datetime.date instances")
        if self.maturity_date <= self.issue_date:
            raise ValueError(
                f"maturity_date ({self.maturity_date}) must be after issue_date ({self.issue_date})"
            )
        if self.day_count not in VALID_DAY_COUNTS:
            raise ValueError(
                f"day_count must be one of {VALID_DAY_COUNTS}, got {self.day_count!r}"
            )
        if self.bond_type not in VALID_BOND_TYPES:
            raise ValueError(
                f"bond_type must be one of {VALID_BOND_TYPES}, got {self.bond_type!r}"
            )
        if self.bond_type == "zero_coupon" and self.coupon_rate != Decimal(0):
            raise ValueError("zero_coupon bonds must have coupon_rate == 0")
        _ensure_decimal(self.beta, "beta")
        if self.beta <= Decimal(0):
            raise ValueError(f"beta must be positive, got {self.beta}")

        if self.first_coupon_date is not None:
            if not (self.issue_date < self.first_coupon_date <= self.maturity_date):
                raise ValueError(
                    "first_coupon_date must satisfy issue_date < first_coupon_date <= maturity_date"
                )
        if self.penultimate_coupon_date is not None:
            if not (self.issue_date <= self.penultimate_coupon_date < self.maturity_date):
                raise ValueError(
                    "penultimate_coupon_date must satisfy issue_date <= penultimate_coupon_date < maturity_date"
                )
        if (
            self.first_coupon_date is not None
            and self.penultimate_coupon_date is not None
            and self.first_coupon_date > self.penultimate_coupon_date
        ):
            raise ValueError("first_coupon_date cannot be after penultimate_coupon_date")

        if self.amortization_schedule is not None:
            if len(self.amortization_schedule) == 0:
                raise ValueError("amortization_schedule cannot be empty")
            total = Decimal(0)
            for idx, frac in enumerate(self.amortization_schedule):
                _ensure_decimal(frac, f"amortization_schedule[{idx}]")
                if frac < Decimal(0):
                    raise ValueError("amortization fractions must be non-negative")
                total += frac
            if abs(total - Decimal(1)) > Decimal("1e-12"):
                raise ValueError(
                    f"amortization_schedule fractions must sum to 1, got {total}"
                )
        elif self.bond_type == "amortizing":
            raise ValueError("amortizing bond_type requires amortization_schedule")


@dataclass(frozen=True)
class CashFlow:
    """Single scheduled cash-flow event."""

    payment_date: date
    accrual_start: date
    accrual_end: date
    coupon_amount: Decimal
    principal_amount: Decimal
    total_amount: Decimal
    period_fraction: Decimal
    is_stub: bool = False


@dataclass(frozen=True)
class PricingResult:
    """Deterministic pricing and risk metrics rounded at the output boundary."""

    bond_id: str
    settlement_date: date
    clean_price: Decimal
    dirty_price: Decimal
    accrued_interest: Decimal
    ytm: Decimal
    macaulay_duration: Decimal
    modified_duration: Decimal
    convexity: Decimal
    price_elasticity: Decimal
    exact_dirty_price: Decimal
    exact_accrued_interest: Decimal


@dataclass(frozen=True)
class Receipt:
    """Tamper-evident cryptographic receipt for a priced bond."""

    bond_id: str
    input_mode: str
    input_value: Decimal
    settlement_date: date
    term_sheet: dict[str, Any]
    decimal_context: dict[str, Any]
    cash_flows: tuple[dict[str, str], ...]
    outputs: dict[str, str]
    receipt_hash: str
