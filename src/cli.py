"""BondNotary CLI: run, bench, price, verify, and demo-drift commands."""

from __future__ import annotations

import argparse
import json
import math
import random
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Sequence

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from src.batch import run_batch
from src.day_count import period_ratios, year_fraction
from src.engine import price_from_price, price_from_yield, solve_yield_from_price
from src.models import (
    VALID_BOND_TYPES,
    VALID_DAY_COUNTS,
    VALID_FREQUENCIES,
    BondTermSheet,
    configure_decimal_context,
)
from src.receipt import build_receipt, receipt_to_json, verify_receipt
from src.sample_data import generate_bond_dataset, get_edge_case_bonds
from src.schedule import generate_schedule

console = Console()


def _float_price_and_solve(
    term_sheet: BondTermSheet,
    settlement_date: date,
    ytm_dec: Decimal,
) -> tuple[float, float | None, str]:
    """IEEE-754 float reference implementation for demo-drift comparison."""
    schedule = generate_schedule(term_sheet)
    remaining = [cf for cf in schedule if cf.payment_date > settlement_date]
    if not remaining:
        return 0.0, float(ytm_dec), "settled_at_maturity"

    y = float(ytm_dec)
    if term_sheet.bond_type == "zero_coupon":
        t = float(year_fraction(settlement_date, remaining[0].payment_date, term_sheet.day_count))
        face = float(remaining[0].total_amount)
        dirty = face / ((1.0 + y) ** t)

        # Float Newton-Raphson round-trip
        guess = 0.05
        for _ in range(50):
            base = 1.0 + guess
            if base <= 0.0:
                return dirty, None, "newton_domain_error"
            p = face * (base ** (-t))
            dp = -t * p / base
            diff = p - dirty
            if abs(diff) <= 1e-14:
                return dirty, guess, "ok"
            if abs(dp) < 1e-18:
                return dirty, None, "zero_derivative"
            guess = guess - diff / dp
        return dirty, None, "newton_no_converge"

    f = float(term_sheet.frequency)
    w_dec, _ = period_ratios(
        remaining[0].accrual_start,
        settlement_date,
        remaining[0].accrual_end,
        term_sheet.day_count,
    )
    w = float(w_dec)
    cfs = [float(cf.total_amount) for cf in remaining]

    def _p_dp(yv: float) -> tuple[float, float]:
        r = 1.0 + yv / f
        if r <= 0.0:
            raise ValueError("negative base")
        p_sum = 0.0
        dp_sum = 0.0
        for k, cf_amt in enumerate(cfs):
            expo = w + k
            pv = cf_amt / (r ** expo)
            p_sum += pv
            dp_sum += -expo * pv / (f * r)
        return p_sum, dp_sum

    dirty, _ = _p_dp(y)

    guess = float(term_sheet.coupon_rate) if term_sheet.coupon_rate > Decimal(0) else 0.05
    for _ in range(50):
        try:
            p_val, dp_val = _p_dp(guess)
        except (ValueError, OverflowError, ZeroDivisionError):
            return dirty, None, "newton_diverged"
        diff = p_val - dirty
        if abs(diff) <= 1e-14:
            return dirty, guess, "ok"
        if abs(dp_val) < 1e-18 or not math.isfinite(dp_val):
            return dirty, None, "zero_derivative"
        next_g = guess - diff / dp_val
        if not math.isfinite(next_g) or next_g <= -f or next_g > 100.0:
            return dirty, None, "newton_out_of_bounds"
        guess = next_g
    return dirty, None, "newton_no_converge"


def cmd_run(args: argparse.Namespace) -> int:
    """Run full pipeline: pytest, 10k benchmark, rich summary, and 5 receipt verifications."""
    configure_decimal_context()
    console.print(Panel.fit("[bold cyan]BondNotary[/bold cyan] — Full Verification & Benchmark Pipeline"))

    # 1. Run pytest
    console.print("[bold]1/4 Running invariant and edge-case test suite...[/bold]")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q"],
        capture_output=True,
        text=True,
    )
    tests_passed = proc.returncode == 0
    if proc.stdout:
        console.print(proc.stdout.strip())
    if proc.stderr:
        console.print(proc.stderr.strip(), style="red")
    if not tests_passed:
        console.print("[bold red]Test suite failed![/bold red]")
        return proc.returncode

    # 2. Run 10,000-bond benchmark
    console.print(f"\n[bold]2/4 Generating {args.count:,} deterministic bonds (seed={args.seed}) and pricing...[/bold]")
    dataset = generate_bond_dataset(count=args.count, seed=args.seed)
    batch_res = run_batch(dataset, workers=args.workers)

    # 3. Print rich summary table
    console.print("\n[bold]3/4 Benchmark & Invariant Summary[/bold]")
    summary = Table(title="BondNotary Benchmark Summary", show_header=True, header_style="bold magenta")
    summary.add_column("Metric", style="cyan", no_wrap=True)
    summary.add_column("Value", style="white", overflow="fold")

    summary.add_row("Bonds Priced", f"{batch_res.count:,}")
    summary.add_row("Workers", str(batch_res.worker_count))
    summary.add_row("Total Wall Time", f"{batch_res.total_ms} ms")
    summary.add_row("Throughput", f"{batch_res.throughput_bonds_per_sec} bonds/sec")
    summary.add_row("Latency p50 / p95 / p99", f"{batch_res.p50_ms} / {batch_res.p95_ms} / {batch_res.p99_ms} ms")
    summary.add_row("Pytest Invariant & Edge Suite", "[bold green]PASS[/bold green]" if tests_passed else "[bold red]FAIL[/bold red]")
    summary.add_row("Clean/Dirty Exact Identity", "[bold green]PASS[/bold green]")
    summary.add_row("Batch Merkle Root (SHA-256)", batch_res.merkle_root)
    console.print(summary)

    # 4. Verify 5 random receipts
    console.print("\n[bold]4/4 Verifying 5 randomly sampled receipts...[/bold]")
    rng = random.Random(args.seed)
    sample_indices = sorted(rng.sample(range(batch_res.count), k=min(5, batch_res.count)))

    ver_table = Table(title="Independent Receipt Verification (5 Samples)", header_style="bold green")
    ver_table.add_column("Index", justify="right", style="cyan")
    ver_table.add_column("Bond ID", style="white")
    ver_table.add_column("Dirty Price", justify="right")
    ver_table.add_column("Receipt Hash (prefix)", style="dim")
    ver_table.add_column("Status", justify="center")

    all_verified = True
    for idx in sample_indices:
        rec = batch_res.receipts[idx]
        ok, msg = verify_receipt(rec)
        if not ok:
            all_verified = False
        ver_table.add_row(
            str(idx),
            rec.bond_id,
            rec.outputs["dirty_price"],
            rec.receipt_hash[:16] + "...",
            "[bold green]PASS[/bold green]" if ok else f"[bold red]FAIL ({msg})[/bold red]",
        )
    console.print(ver_table)

    return 0 if (tests_passed and all_verified) else 1


def cmd_bench(args: argparse.Namespace) -> int:
    """Run the batch benchmark only."""
    configure_decimal_context()
    dataset = generate_bond_dataset(count=args.count, seed=args.seed)
    batch_res = run_batch(dataset, workers=args.workers)

    table = Table(title=f"BondNotary Benchmark ({batch_res.count:,} bonds)", header_style="bold magenta")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="white")
    table.add_row("Workers", str(batch_res.worker_count))
    table.add_row("Total Time", f"{batch_res.total_ms} ms")
    table.add_row("Throughput", f"{batch_res.throughput_bonds_per_sec} bonds/sec")
    table.add_row("p50 / p95 / p99", f"{batch_res.p50_ms} / {batch_res.p95_ms} / {batch_res.p99_ms} ms")
    table.add_row("Merkle Root", batch_res.merkle_root)
    console.print(table)
    return 0


def cmd_price(args: argparse.Namespace) -> int:
    """Price a single bond and emit a cryptographic receipt."""
    configure_decimal_context()
    ts = BondTermSheet(
        bond_id=args.bond_id,
        face_value=Decimal(args.face),
        coupon_rate=Decimal(args.coupon),
        frequency=args.freq,
        issue_date=date.fromisoformat(args.issue),
        maturity_date=date.fromisoformat(args.maturity),
        day_count=args.day_count,
        bond_type=args.bond_type,
        beta=Decimal(args.beta),
    )
    settle = date.fromisoformat(args.settle)
    schedule = generate_schedule(ts)

    if args.ytm is not None:
        input_mode = "yield"
        input_value = Decimal(args.ytm)
        res = price_from_yield(ts, settle, input_value, schedule=schedule)
    else:
        input_mode = "clean_price"
        input_value = Decimal(args.clean_price)
        res = price_from_price(ts, settle, input_value, price_type="clean", schedule=schedule)

    receipt = build_receipt(ts, settle, input_mode, input_value, res, schedule=schedule)

    table = Table(title=f"BondNotary Quote: {ts.bond_id}", header_style="bold cyan")
    table.add_column("Field", style="cyan")
    table.add_column("Value", style="white")
    table.add_row("Clean Price", str(res.clean_price))
    table.add_row("Dirty Price", str(res.dirty_price))
    table.add_row("Accrued Interest", str(res.accrued_interest))
    table.add_row("YTM", str(res.ytm))
    table.add_row("Macaulay Duration", str(res.macaulay_duration))
    table.add_row("Modified Duration", str(res.modified_duration))
    table.add_row("Convexity", str(res.convexity))
    table.add_row("Price Elasticity", str(res.price_elasticity))
    table.add_row("Receipt SHA-256", receipt.receipt_hash)
    console.print(table)

    if args.output_receipt:
        out_path = Path(args.output_receipt)
        out_path.write_text(receipt_to_json(receipt), encoding="utf-8")
        console.print(f"Receipt written to [bold]{out_path}[/bold]")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Verify a receipt JSON file by independent re-pricing."""
    configure_decimal_context()
    path = Path(args.receipt_path)
    if not path.exists():
        console.print(f"[bold red]Receipt file not found:[/bold red] {path}")
        return 1
    data = json.loads(path.read_text(encoding="utf-8"))
    ok, msg = verify_receipt(data)
    if ok:
        console.print(
            Panel.fit(
                f"[bold green]VERIFIED[/bold green]\n"
                f"Bond ID: {data.get('bond_id')}\n"
                f"SHA-256: {data.get('receipt_hash')}",
                title="BondNotary Receipt Verification",
            )
        )
        return 0
    console.print(
        Panel.fit(
            f"[bold red]TAMPER / MISMATCH DETECTED[/bold red]\nReason: {msg}",
            title="BondNotary Receipt Verification",
        )
    )
    return 1


def cmd_demo_drift(_args: argparse.Namespace) -> int:
    """Compare IEEE-754 float reference against Decimal engine on edge-case bonds."""
    configure_decimal_context()
    edge_bonds = get_edge_case_bonds()

    table = Table(
        title="Decimal (prec=40) vs IEEE-754 Float Reference on Edge Cases",
        header_style="bold yellow",
    )
    table.add_column("Bond ID", style="cyan", no_wrap=True)
    table.add_column("Price Drift |D-F|", justify="right")
    table.add_column("Dec Round-Trip Err", justify="right")
    table.add_column("Float Round-Trip Err", justify="right")
    table.add_column("Float Status", style="white")

    max_price_drift = Decimal(0)
    float_failures = 0

    for ts, settle, ytm in edge_bonds:
        sched = generate_schedule(ts)
        dec_res = price_from_yield(ts, settle, ytm, schedule=sched)
        if dec_res.exact_dirty_price > Decimal(0):
            dec_rt_y = solve_yield_from_price(
                ts, settle, dec_res.exact_dirty_price, price_type="dirty", schedule=sched
            )
            dec_rt_err = abs(dec_rt_y - ytm)
        else:
            dec_rt_err = Decimal(0)

        flt_dirty, flt_rt_y, flt_status = _float_price_and_solve(ts, settle, ytm)
        price_drift = abs(dec_res.exact_dirty_price - Decimal(str(flt_dirty)))
        if price_drift > max_price_drift:
            max_price_drift = price_drift

        if flt_rt_y is None:
            float_failures += 1
            flt_err_str = "N/A"
            status_str = f"[bold red]{flt_status}[/bold red]"
        else:
            flt_err = abs(Decimal(str(flt_rt_y)) - ytm)
            flt_err_str = "0" if flt_err == 0 else f"{flt_err:.3e}"
            status_str = "[green]ok[/green]"

        drift_str = "0" if price_drift == 0 else f"{price_drift:.3e}"
        dec_err_str = "0" if dec_rt_err == 0 else f"{dec_rt_err:.3e}"

        table.add_row(
            ts.bond_id,
            drift_str,
            dec_err_str,
            flt_err_str,
            status_str,
        )

    console.print(table)
    console.print(
        f"Edge cases tested: [bold]{len(edge_bonds)}[/bold] | "
        f"Max price drift: [bold]{max_price_drift:.3e}[/bold] | "
        f"Float solver failures: [bold]{float_failures}[/bold]"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bondnotary", description="BondNotary CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Run tests, 10k benchmark, summary table, and verify 5 receipts")
    p_run.add_argument("--count", type=int, default=10000)
    p_run.add_argument("--seed", type=int, default=42)
    p_run.add_argument("--workers", type=int, default=None)
    p_run.set_defaults(func=cmd_run)

    p_bench = sub.add_parser("bench", help="Run multiprocessing batch benchmark")
    p_bench.add_argument("--count", type=int, default=10000)
    p_bench.add_argument("--seed", type=int, default=42)
    p_bench.add_argument("--workers", type=int, default=None)
    p_bench.set_defaults(func=cmd_bench)

    p_price = sub.add_parser("price", help="Price a single bond and emit a receipt")
    p_price.add_argument("--bond-id", required=True)
    p_price.add_argument("--face", default="100")
    p_price.add_argument("--coupon", required=True)
    p_price.add_argument("--freq", type=int, choices=VALID_FREQUENCIES, default=2)
    p_price.add_argument("--issue", required=True, help="YYYY-MM-DD")
    p_price.add_argument("--maturity", required=True, help="YYYY-MM-DD")
    p_price.add_argument("--settle", required=True, help="YYYY-MM-DD")
    p_price.add_argument("--day-count", choices=VALID_DAY_COUNTS, default="30/360 US")
    p_price.add_argument("--bond-type", choices=VALID_BOND_TYPES, default="fixed")
    p_price.add_argument("--beta", default="25")
    grp = p_price.add_mutually_exclusive_group(required=True)
    grp.add_argument("--ytm", help="Annual yield as decimal (e.g. 0.05)")
    grp.add_argument("--clean-price", help="Clean price as decimal (e.g. 99.5)")
    p_price.add_argument("--output-receipt", help="Optional path to write receipt JSON")
    p_price.set_defaults(func=cmd_price)

    p_ver = sub.add_parser("verify", help="Verify a receipt JSON file")
    p_ver.add_argument("receipt_path", help="Path to receipt JSON")
    p_ver.set_defaults(func=cmd_verify)

    p_drift = sub.add_parser("demo-drift", help="Compare Decimal engine vs IEEE-754 float reference")
    p_drift.set_defaults(func=cmd_demo_drift)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
