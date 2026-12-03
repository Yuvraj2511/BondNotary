"""Multiprocessing batch pricer with per-worker Decimal context and latency percentiles."""

from __future__ import annotations

import multiprocessing as mp
import os
import time
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Sequence

from src.engine import price_from_yield
from src.models import BondTermSheet, PricingResult, Receipt, configure_decimal_context
from src.receipt import build_receipt, compute_merkle_root
from src.schedule import generate_schedule

BondInput = tuple[BondTermSheet, date, Decimal]


@dataclass(frozen=True)
class BatchResult:
    """Aggregated batch pricing output, latency statistics, and Merkle root."""

    count: int
    worker_count: int
    total_ms: Decimal
    throughput_bonds_per_sec: Decimal
    p50_ms: Decimal
    p95_ms: Decimal
    p99_ms: Decimal
    merkle_root: str
    results: tuple[PricingResult, ...]
    receipts: tuple[Receipt, ...]


def _init_worker() -> None:
    """Initialize each worker process with prec=40, ROUND_HALF_EVEN Decimal context."""
    configure_decimal_context()


def _price_one(item: BondInput) -> tuple[PricingResult, Receipt, int]:
    """Price a single bond, build its receipt, and measure elapsed nanoseconds."""
    t0 = time.perf_counter_ns()
    term_sheet, settlement_date, ytm = item
    schedule = generate_schedule(term_sheet)
    result = price_from_yield(term_sheet, settlement_date, ytm, schedule=schedule)
    receipt = build_receipt(
        term_sheet=term_sheet,
        settlement_date=settlement_date,
        input_mode="yield",
        input_value=ytm,
        result=result,
        schedule=schedule,
    )
    elapsed_ns = time.perf_counter_ns() - t0
    return result, receipt, elapsed_ns


def _percentile_ms(sorted_ns: list[int], pct: int) -> Decimal:
    """Compute percentile from sorted nanosecond timings, returning milliseconds."""
    if not sorted_ns:
        return Decimal(0)
    idx = (pct * (len(sorted_ns) - 1)) // 100
    return (Decimal(sorted_ns[idx]) / Decimal(1_000_000)).quantize(Decimal("0.0001"))


def run_batch(
    bonds: Sequence[BondInput],
    workers: int | None = None,
) -> BatchResult:
    """Price a sequence of bonds in parallel while preserving deterministic input order."""
    configure_decimal_context()
    total_count = len(bonds)
    if workers is None:
        workers = os.cpu_count() or 1
    if workers < 1:
        raise ValueError(f"workers must be >= 1, got {workers}")

    wall_start = time.perf_counter_ns()

    if workers == 1 or total_count < 32:
        raw_outputs = [_price_one(item) for item in bonds]
    else:
        chunksize = max(1, total_count // (workers * 4))
        with mp.Pool(processes=workers, initializer=_init_worker) as pool:
            raw_outputs = pool.map(_price_one, bonds, chunksize=chunksize)

    wall_ns = time.perf_counter_ns() - wall_start

    results = tuple(item[0] for item in raw_outputs)
    receipts = tuple(item[1] for item in raw_outputs)
    latencies_ns = sorted(item[2] for item in raw_outputs)

    total_ms = (Decimal(wall_ns) / Decimal(1_000_000)).quantize(Decimal("0.01"))
    if wall_ns > 0:
        throughput = (
            Decimal(total_count) * Decimal(1_000_000_000) / Decimal(wall_ns)
        ).quantize(Decimal("0.01"))
    else:
        throughput = Decimal(0)

    merkle_root = compute_merkle_root(receipts)

    return BatchResult(
        count=total_count,
        worker_count=workers,
        total_ms=total_ms,
        throughput_bonds_per_sec=throughput,
        p50_ms=_percentile_ms(latencies_ns, 50),
        p95_ms=_percentile_ms(latencies_ns, 95),
        p99_ms=_percentile_ms(latencies_ns, 99),
        merkle_root=merkle_root,
        results=results,
        receipts=receipts,
    )
