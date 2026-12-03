**Submission Header:** Problem 1 - High-Precision Bond Pricing Engine | **Candidate Name:** Yuvraj Singh | **Institution & Roll Identifier:** VIT | 23BCE0376 | **GitHub Repository Link:** https://github.com/Yuvraj2511/BondNotary | **Target Commit Hash:** 437919a9c1ba5eb04d2f89a523b175cb65d09446

## 1. Problem Definition
Institutional bond pricing fails when IEEE-754 `float` arithmetic introduces rounding drift across multi-period cash-flow summations, day-count fractions, and iterative yield solvers—causing identical term sheets to diverge across workers or audits. **BondNotary** eliminates float drift using a deterministic fixed-point `decimal.Decimal` engine paired with a tamper-evident `SHA-256` receipt and batch Merkle root so anyone can independently re-verify every quote.

## 2. Solution Approach with Usecase
1. **Quote:** Submit a `BondTermSheet`, settlement date, and yield (or clean price) via `cli.py price` or `batch.py`.
2. **Schedule & Price:** Generate the coupon schedule backward from maturity, compute exact `Decimal` day-count fractions, price the bond, and compute risk metrics and demand elasticity.
3. **Attest:** Emit a `Receipt` containing canonical JSON (inputs, `Decimal` context, normalized cash flows, outputs) and its `SHA-256` digest; batches emit an order-preserving Merkle root.
4. **Verify:** Auditors run `cli.py verify <receipt.json>`, which re-prices from embedded inputs and confirms the `SHA-256` hash matches.

**Trade-off:** Pure `Decimal` (`prec=40`) sacrifices hardware float speed for bit-exact cross-platform reproducibility.

## 3. User Interface Design
CLI (`src/cli.py`) rendered with `rich` tables:
- `run`: Runs `pytest`, prices 10,000 bonds, prints benchmark/invariant metrics and Merkle root, and verifies 5 random receipts.
- `bench`: Runs multiprocessing benchmark (`--count`, `--seed`, `--workers`).
- `price`: Quotes a single bond and optionally writes a JSON receipt.
- `verify <path>`: Re-prices a receipt JSON and reports `VERIFIED` or `TAMPER / MISMATCH DETECTED`.
- `demo-drift`: Compares `Decimal` vs `float` on 30 edge-case bonds.

## 4. System Architecture & Technical Approach
All math uses `decimal.Decimal` (`prec=40`, `ROUND_HALF_EVEN`), rounding only at output boundaries (price 6 dp, yield 10 dp).
- **Pricing (street convention):** With frequency $f \in \{1,2,4\}$, yield $y$, remaining period fraction $w$, and remaining coupons $N$:
  $$\text{Dirty} = \sum_{k=0}^{N-1} \frac{CF_k}{(1+y/f)^{w+k}}, \quad \text{Accrued} = C \cdot \frac{\text{days}_{\text{accrued}}}{\text{days}_{\text{period}}}, \quad \text{Clean} = \text{Dirty} - \text{Accrued}$$
  Zero-coupon bonds use annual compounding $\text{Dirty} = \text{Face}/(1+y)^t$.
- **YTM Solver:** Newton-Raphson with analytic derivative (`tol=1e-14`, max 50 iterations), falling back to bisection on $[-0.99, 10]$ if Newton diverges, leaves the bracket, or hits near-zero derivative.
- **Risk & Elasticity:** Analytic Macaulay/Modified Duration and Convexity. Log-linear order-book demand $Q(y)=Q_0 \exp(\beta(y-y_0))$ ($\beta=25$) yields closed-form elasticity $\varepsilon_d = -\beta / \text{ModDur}$ without `exp()`.
- **Primitives:** Frozen dataclasses (`BondTermSheet`, `CashFlow`, `PricingResult`, `Receipt`), `multiprocessing.Pool` with per-worker context init, and binary `SHA-256` Merkle tree.

## 5. Invariants, Concurrency & Edge Conditions
`tests/test_invariants.py` and `tests/test_edge_cases.py` (33 tests) verify:
- Par identity ($\text{Clean}=100$ within $10^{-9}$), exact $\text{Dirty}-\text{Clean}=\text{Accrued}$, strict monotonicity, yield round-trip ($<10^{-10}$), exact PV summation, and AST no-`float` guard across pricing modules.
- Determinism: 100 identical runs produce identical hashes; 1-worker and 4-worker batches produce identical Merkle roots.
- Edge cases: maturity $=$ settlement, 0% coupon, negative/distressed yields, Feb 29 leap-day maturities, `ACT/ACT ISDA` year-boundary splits, short/long stubs, Modified Following month-end roll, amortizing schedules, and tamper rejection.

## 6. Empirical Benchmarks & Performance Metrics
Executed via `python -m src.cli run` on Python 3.10.11 (Windows 10, 12-core Intel64, 12 workers, `seed=42`, 10,000 bonds):
- **Tests:** 33 passed in 0.90s.
- **Total Wall Time:** `1599.81 ms` | **Throughput:** `6250.73 bonds/sec`
- **Per-Bond Latency:** `p50 = 0.4371 ms`, `p95 = 1.2016 ms`, `p99 = 1.7512 ms`
- **Batch Merkle Root:** `baf66f1f65795a81313b6f16aaad25ff0c715e003d54861e0459d703304f1aa2`
- **Sample Verification:** 5/5 sampled receipts `PASS`.

## 7. Trade-Off Analysis & Scalability Limits
Software `Decimal` (`prec=40`) is slower per operation than IEEE-754 `float`, and `multiprocessing` incurs pickle/IPC overhead. At $10\times$ scale (100,000+ bonds), pickling nested `Receipt` dicts and single-process Merkle tree construction become bottlenecks. Remediation: stream compact binary inputs over shared memory, compute subtree Merkle roots per worker, and merge only the $W$ subtree roots in the coordinator.

## 8. AI Assistance Audit Log (Mandatory)
- **Tools Used:** Antigravity (Gemini 4 Hydrogen).
- **Real Issues Diagnosed:** During initial test execution, three assertions failed due to subtle calendar/rounding interactions: (1) weekend maturity/coupon dates (`2025-06-15`, `2024-06-15`) rolled forward under Modified Following, shifting maturity settlement and stub length; and (2) passing 6-dp rounded `clean_price` into the $10^{-10}$ yield round-trip check introduced $3.27\times 10^{-9}$ quantization error (fixed by round-tripping `exact_dirty_price`).
- **`demo-drift` Findings:** Across 30 edge cases, IEEE-754 `float` showed up to `1.254e-10` price drift (`EDGE-LARGE-FACE`) and `2.178e-13` (`EDGE-30Y-QUARTERLY`), while `Decimal` round-trip error stayed $\le 3.203\times 10^{-17}$.
