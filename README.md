# BondNotary — High-Precision Bond Pricing Engine

> **A bond pricing engine where every price ships with a tamper-evident receipt that anyone can re-verify.**

## Architecture Flow

```
BondTermSheet + SettlementDate + Yield/Price
        │
        ▼
[src/schedule.py]  Backward coupon schedule + Modified Following roll + stubs
        │
        ▼
[src/day_count.py] Fixed-point Decimal (prec=40, ROUND_HALF_EVEN):
                   30/360 US | ACT/365F | ACT/360 | ACT/ACT ISDA | EXACT
        │
        ▼
[src/engine.py]    Street-convention Dirty/Accrued/Clean, Newton-Raphson +
                   bisection fallback YTM solver, Macaulay/Modified Duration,
                   analytic Convexity, log-linear Price Elasticity (-beta/ModDur)
        │
        ▼
[src/receipt.py]   Canonical JSON (sorted keys, Decimals as strings) -> SHA-256
                   Batch Merkle Root (input-order binary SHA-256 tree)
        │
        ▼
[src/batch.py]     Multiprocessing Pool (per-worker Decimal context, ordered map)
```

## Single Run Command

```bash
make run
# or directly:
python -m src.cli run
# or via Docker:
docker build -t yubi-bond-engine . && docker run --rm yubi-bond-engine
```

This runs the full `pytest` invariant and edge-case suite, prices 10,000 deterministic bonds, prints a `rich` summary table (throughput, p50/p95/p99 latency, invariants, Merkle root), and independently verifies 5 randomly sampled receipts.

## CLI Commands

- `python -m src.cli run` — Full test + 10k benchmark + 5-receipt verification pipeline.
- `python -m src.cli bench --count 10000 --seed 42` — Batch pricing benchmark.
- `python -m src.cli price --bond-id ... --coupon 0.05 --issue 2023-05-15 --maturity 2028-05-15 --settle 2025-07-10 --ytm 0.045 --output-receipt receipt.json` — Price a single bond and emit a receipt.
- `python -m src.cli verify receipt.json` — Re-price from receipt inputs and confirm SHA-256 match.
- `python -m src.cli demo-drift` — Compare Decimal (`prec=40`) vs IEEE-754 `float` on 30 edge-case bonds.
