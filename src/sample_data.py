"""Deterministic bond dataset generator using pure integer/Decimal arithmetic."""

from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import Decimal

from src.models import VALID_DAY_COUNTS, VALID_FREQUENCIES, BondTermSheet

BondInput = tuple[BondTermSheet, date, Decimal]


def get_edge_case_bonds() -> list[BondInput]:
    """Return a fixed suite of ~30 real-world-style edge-case bonds."""
    cases: list[BondInput] = [
        # 1. Leap-day maturity
        (
            BondTermSheet(
                bond_id="EDGE-LEAP-MATURITY",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.05"),
                frequency=2,
                issue_date=date(2024, 2, 29),
                maturity_date=date(2028, 2, 29),
                day_count="ACT/ACT ISDA",
            ),
            date(2025, 6, 15),
            Decimal("0.045"),
        ),
        # 2. Maturity on a Saturday -> Modified Following rolls to Monday
        (
            BondTermSheet(
                bond_id="EDGE-WEEKEND-MATURITY",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.06"),
                frequency=2,
                issue_date=date(2023, 8, 15),
                maturity_date=date(2026, 8, 15),
                day_count="ACT/365F",
            ),
            date(2025, 1, 10),
            Decimal("0.055"),
        ),
        # 3. Modified Following crossing month end (2026-01-31 is Saturday -> rolls back to Fri 2026-01-30)
        (
            BondTermSheet(
                bond_id="EDGE-MOD-FOLLOWING-EOM",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.04"),
                frequency=2,
                issue_date=date(2024, 1, 31),
                maturity_date=date(2026, 1, 31),
                day_count="30/360 US",
            ),
            date(2025, 3, 17),
            Decimal("0.042"),
        ),
        # 4. Settlement exactly on a coupon date (par bond)
        (
            BondTermSheet(
                bond_id="EDGE-SETTLE-ON-COUPON-PAR",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.05"),
                frequency=2,
                issue_date=date(2023, 1, 15),
                maturity_date=date(2028, 1, 15),
                day_count="30/360 US",
            ),
            date(2025, 1, 15),
            Decimal("0.05"),
        ),
        # 5. Settlement on issue date
        (
            BondTermSheet(
                bond_id="EDGE-SETTLE-ON-ISSUE",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.065"),
                frequency=4,
                issue_date=date(2025, 3, 3),
                maturity_date=date(2030, 3, 3),
                day_count="ACT/360",
            ),
            date(2025, 3, 3),
            Decimal("0.06"),
        ),
        # 6. Settlement == maturity date
        (
            BondTermSheet(
                bond_id="EDGE-SETTLE-AT-MATURITY",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.05"),
                frequency=2,
                issue_date=date(2022, 5, 15),
                maturity_date=date(2025, 5, 15),
                day_count="ACT/365F",
            ),
            date(2025, 5, 15),
            Decimal("0.05"),
        ),
        # 7. Single remaining coupon (near maturity)
        (
            BondTermSheet(
                bond_id="EDGE-SINGLE-REMAINING-CPN",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.07"),
                frequency=2,
                issue_date=date(2022, 10, 15),
                maturity_date=date(2025, 10, 15),
                day_count="ACT/365F",
            ),
            date(2025, 7, 1),
            Decimal("0.05"),
        ),
        # 8. 0% coupon fixed-rate bond
        (
            BondTermSheet(
                bond_id="EDGE-ZERO-PERCENT-FIXED",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0"),
                frequency=2,
                issue_date=date(2023, 4, 15),
                maturity_date=date(2027, 4, 15),
                day_count="30/360 US",
            ),
            date(2025, 2, 10),
            Decimal("0.04"),
        ),
        # 9. Zero-coupon bond ACT/365F
        (
            BondTermSheet(
                bond_id="EDGE-ZERO-COUPON-ACT365F",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0"),
                frequency=1,
                issue_date=date(2020, 1, 15),
                maturity_date=date(2030, 1, 15),
                day_count="ACT/365F",
                bond_type="zero_coupon",
            ),
            date(2025, 6, 20),
            Decimal("0.0525"),
        ),
        # 10. Zero-coupon bond negative yield
        (
            BondTermSheet(
                bond_id="EDGE-ZERO-COUPON-NEG-YIELD",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0"),
                frequency=1,
                issue_date=date(2022, 6, 1),
                maturity_date=date(2027, 6, 1),
                day_count="ACT/ACT ISDA",
                bond_type="zero_coupon",
            ),
            date(2025, 1, 15),
            Decimal("-0.0075"),
        ),
        # 11. Negative yield fixed-rate bond
        (
            BondTermSheet(
                bond_id="EDGE-NEGATIVE-YIELD",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.01"),
                frequency=1,
                issue_date=date(2021, 9, 15),
                maturity_date=date(2026, 9, 15),
                day_count="ACT/ACT ISDA",
            ),
            date(2024, 12, 2),
            Decimal("-0.015"),
        ),
        # 12. Deep negative yield (-35%)
        (
            BondTermSheet(
                bond_id="EDGE-DEEP-NEGATIVE-YIELD",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.02"),
                frequency=2,
                issue_date=date(2023, 3, 15),
                maturity_date=date(2026, 3, 15),
                day_count="ACT/365F",
            ),
            date(2024, 11, 15),
            Decimal("-0.35"),
        ),
        # 13. Distressed high-yield (60%)
        (
            BondTermSheet(
                bond_id="EDGE-DISTRESSED-60PCT",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.12"),
                frequency=2,
                issue_date=date(2023, 5, 15),
                maturity_date=date(2028, 5, 15),
                day_count="30/360 US",
            ),
            date(2025, 1, 20),
            Decimal("0.60"),
        ),
        # 14. Extreme high-yield (250%)
        (
            BondTermSheet(
                bond_id="EDGE-EXTREME-YIELD-250PCT",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.08"),
                frequency=4,
                issue_date=date(2024, 1, 15),
                maturity_date=date(2027, 1, 15),
                day_count="ACT/360",
            ),
            date(2025, 2, 3),
            Decimal("2.50"),
        ),
        # 15. Tiny yield (1 bp = 0.0001)
        (
            BondTermSheet(
                bond_id="EDGE-TINY-YIELD-1BP",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.03"),
                frequency=2,
                issue_date=date(2022, 7, 15),
                maturity_date=date(2029, 7, 15),
                day_count="EXACT",
            ),
            date(2025, 4, 1),
            Decimal("0.0001"),
        ),
        # 16. Short first stub
        (
            BondTermSheet(
                bond_id="EDGE-SHORT-FIRST-STUB",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.055"),
                frequency=2,
                issue_date=date(2024, 4, 1),
                maturity_date=date(2027, 6, 15),
                day_count="ACT/365F",
                first_coupon_date=date(2024, 6, 15),
            ),
            date(2024, 5, 10),
            Decimal("0.05"),
        ),
        # 17. Long first stub
        (
            BondTermSheet(
                bond_id="EDGE-LONG-FIRST-STUB",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.048"),
                frequency=2,
                issue_date=date(2023, 10, 1),
                maturity_date=date(2027, 6, 15),
                day_count="ACT/365F",
                first_coupon_date=date(2024, 6, 15),
            ),
            date(2024, 2, 15),
            Decimal("0.05"),
        ),
        # 18. Short last stub
        (
            BondTermSheet(
                bond_id="EDGE-SHORT-LAST-STUB",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.06"),
                frequency=2,
                issue_date=date(2023, 6, 15),
                maturity_date=date(2026, 8, 15),
                day_count="30/360 US",
                penultimate_coupon_date=date(2026, 6, 15),
            ),
            date(2025, 3, 10),
            Decimal("0.058"),
        ),
        # 19. Long last stub
        (
            BondTermSheet(
                bond_id="EDGE-LONG-LAST-STUB",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.052"),
                frequency=2,
                issue_date=date(2023, 6, 15),
                maturity_date=date(2027, 9, 15),
                day_count="ACT/ACT ISDA",
                penultimate_coupon_date=date(2026, 12, 15),
            ),
            date(2025, 4, 20),
            Decimal("0.051"),
        ),
        # 20. Amortizing bond (4 equal quarterly repayments)
        (
            BondTermSheet(
                bond_id="EDGE-AMORTIZING-EQUAL",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.06"),
                frequency=4,
                issue_date=date(2025, 1, 15),
                maturity_date=date(2026, 1, 15),
                day_count="ACT/360",
                bond_type="amortizing",
                amortization_schedule=(
                    Decimal("0.25"),
                    Decimal("0.25"),
                    Decimal("0.25"),
                    Decimal("0.25"),
                ),
            ),
            date(2025, 3, 1),
            Decimal("0.055"),
        ),
        # 21. Amortizing bond (step-up schedule)
        (
            BondTermSheet(
                bond_id="EDGE-AMORTIZING-STEPUP",
                face_value=Decimal("1000"),
                coupon_rate=Decimal("0.0725"),
                frequency=2,
                issue_date=date(2024, 1, 15),
                maturity_date=date(2026, 1, 15),
                day_count="30/360 US",
                bond_type="amortizing",
                amortization_schedule=(
                    Decimal("0.1"),
                    Decimal("0.2"),
                    Decimal("0.3"),
                    Decimal("0.4"),
                ),
            ),
            date(2024, 9, 10),
            Decimal("0.068"),
        ),
        # 22. Injectable holiday set triggering Modified Following
        (
            BondTermSheet(
                bond_id="EDGE-HOLIDAY-CALENDAR",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.045"),
                frequency=2,
                issue_date=date(2024, 1, 15),
                maturity_date=date(2026, 1, 15),
                day_count="ACT/365F",
                holidays=(date(2025, 1, 15), date(2026, 1, 15)),
            ),
            date(2024, 10, 1),
            Decimal("0.047"),
        ),
        # 23. ACT/ACT ISDA leap-year boundary split
        (
            BondTermSheet(
                bond_id="EDGE-ISDA-LEAP-SPLIT",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.04"),
                frequency=1,
                issue_date=date(2023, 7, 1),
                maturity_date=date(2026, 7, 1),
                day_count="ACT/ACT ISDA",
            ),
            date(2024, 3, 15),
            Decimal("0.042"),
        ),
        # 24. 30/360 US end-of-February rule
        (
            BondTermSheet(
                bond_id="EDGE-30360-FEB-END",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.05"),
                frequency=2,
                issue_date=date(2024, 2, 29),
                maturity_date=date(2026, 8, 31),
                day_count="30/360 US",
            ),
            date(2025, 2, 28),
            Decimal("0.05"),
        ),
        # 25. Quarterly 30-year long bond
        (
            BondTermSheet(
                bond_id="EDGE-30Y-QUARTERLY",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.0625"),
                frequency=4,
                issue_date=date(2020, 3, 15),
                maturity_date=date(2050, 3, 15),
                day_count="30/360 US",
            ),
            date(2025, 5, 20),
            Decimal("0.058"),
        ),
        # 26. Zero-coupon near maturity (1 day left)
        (
            BondTermSheet(
                bond_id="EDGE-ZERO-1DAY-LEFT",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0"),
                frequency=1,
                issue_date=date(2024, 6, 10),
                maturity_date=date(2025, 6, 10),
                day_count="ACT/365F",
                bond_type="zero_coupon",
            ),
            date(2025, 6, 9),
            Decimal("0.05"),
        ),
        # 27. EXACT day count convention
        (
            BondTermSheet(
                bond_id="EDGE-EXACT-DAYCOUNT",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.055"),
                frequency=2,
                issue_date=date(2023, 11, 15),
                maturity_date=date(2027, 11, 15),
                day_count="EXACT",
            ),
            date(2025, 3, 12),
            Decimal("0.049"),
        ),
        # 28. High face value institutional lot ($1,000,000)
        (
            BondTermSheet(
                bond_id="EDGE-LARGE-FACE",
                face_value=Decimal("1000000"),
                coupon_rate=Decimal("0.0475"),
                frequency=2,
                issue_date=date(2022, 9, 15),
                maturity_date=date(2032, 9, 15),
                day_count="30/360 US",
            ),
            date(2025, 1, 22),
            Decimal("0.05125"),
        ),
        # 29. Deep discount low coupon
        (
            BondTermSheet(
                bond_id="EDGE-DEEP-DISCOUNT",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.005"),
                frequency=2,
                issue_date=date(2021, 5, 15),
                maturity_date=date(2031, 5, 15),
                day_count="ACT/365F",
            ),
            date(2025, 4, 15),
            Decimal("0.095"),
        ),
        # 30. Deep premium high coupon
        (
            BondTermSheet(
                bond_id="EDGE-DEEP-PREMIUM",
                face_value=Decimal("100"),
                coupon_rate=Decimal("0.14"),
                frequency=2,
                issue_date=date(2023, 2, 15),
                maturity_date=date(2033, 2, 15),
                day_count="30/360 US",
            ),
            date(2025, 2, 18),
            Decimal("0.032"),
        ),
    ]
    return cases


def generate_bond_dataset(count: int = 10000, seed: int = 42) -> list[BondInput]:
    """Deterministically generate a mixed portfolio of edge-case and synthetic bonds.

    Uses only random.Random(seed) integer operations (randrange/choice), never float.
    """
    if count <= 0:
        raise ValueError(f"count must be positive, got {count}")

    rng = random.Random(seed)
    edge_cases = get_edge_case_bonds()
    if count <= len(edge_cases):
        return edge_cases[:count]

    dataset: list[BondInput] = list(edge_cases)
    remaining_count = count - len(edge_cases)

    base_year_choices = (2018, 2019, 2020, 2021, 2022, 2023, 2024)
    face_choices = (Decimal("100"), Decimal("1000"))

    for idx in range(remaining_count):
        bond_id = f"BOND-{seed}-{idx:05d}"
        face = rng.choice(face_choices)
        day_count = rng.choice(VALID_DAY_COUNTS)
        freq = rng.choice(VALID_FREQUENCIES)
        issue_year = rng.choice(base_year_choices)
        issue_month = rng.randrange(1, 13)
        issue_day = rng.randrange(1, 29)
        issue_date = date(issue_year, issue_month, issue_day)

        # Tenor between 1 and 15 years
        tenor_years = rng.randrange(1, 16)
        # Occasional odd stub offset in days
        archetype = rng.randrange(0, 10)

        first_cpn: date | None = None
        penult_cpn: date | None = None

        if archetype == 0:
            # Zero-coupon
            bond_type = "zero_coupon"
            coupon_rate = Decimal(0)
            maturity_date = date(issue_year + tenor_years, issue_month, issue_day)
        else:
            bond_type = "fixed"
            # Coupon in bps: 0 to 1200 bps
            coupon_bps = rng.randrange(50, 1201, 25)
            coupon_rate = Decimal(coupon_bps) / Decimal(10000)
            maturity_date = date(issue_year + tenor_years, issue_month, issue_day)

            if archetype == 1 and tenor_years >= 2:
                # Odd first stub
                stub_shift = rng.choice((-45, -20, 25, 45))
                candidate = issue_date + timedelta(days=(12 // freq) * 30 + stub_shift)
                if issue_date < candidate < maturity_date:
                    first_cpn = candidate
            elif archetype == 2 and tenor_years >= 2:
                # Odd last stub
                stub_shift = rng.choice((-45, -20, 25, 45))
                candidate = maturity_date - timedelta(days=(12 // freq) * 30 + stub_shift)
                if issue_date < candidate < maturity_date:
                    penult_cpn = candidate

        # Yield regime: par/premium/discount, distressed (up to 60%), negative
        yield_regime = rng.randrange(0, 20)
        if yield_regime == 0:
            # Negative yield (-300 bps to -10 bps)
            ytm_bps = -rng.randrange(10, 301, 5)
        elif yield_regime == 1:
            # Distressed high yield (15% to 60%)
            ytm_bps = rng.randrange(1500, 6001, 25)
        elif yield_regime == 2 and bond_type == "fixed":
            # Exact par yield
            ytm_bps = int(coupon_rate * Decimal(10000))
        else:
            # Normal yield (50 bps to 1200 bps)
            ytm_bps = rng.randrange(50, 1201, 5)
        ytm = Decimal(ytm_bps) / Decimal(10000)

        # Settlement date strictly within [issue_date, maturity_date - 1]
        total_days = (maturity_date - issue_date).days
        if yield_regime == 3 and total_days > 30:
            # Near-maturity (1 to 30 days left)
            settle_offset = total_days - rng.randrange(1, 30)
        else:
            settle_offset = rng.randrange(0, total_days)
        settlement_date = issue_date + timedelta(days=settle_offset)

        ts = BondTermSheet(
            bond_id=bond_id,
            face_value=face,
            coupon_rate=coupon_rate,
            frequency=freq,
            issue_date=issue_date,
            maturity_date=maturity_date,
            day_count=day_count,
            bond_type=bond_type,
            first_coupon_date=first_cpn,
            penultimate_coupon_date=penult_cpn,
        )
        dataset.append((ts, settlement_date, ytm))

    return dataset
