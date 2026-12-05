from __future__ import annotations

import argparse
import json
import platform
import time
from pathlib import Path
from typing import Any

from aegis.adapter.schema import load_jsonl_events
from aegis.adapter.tournament import TournamentAdapter
from aegis.agents.strategy import AegisStrategy
from aegis.config import load_config
from aegis.eval.report import write_report
from aegis.eval.runner import EpisodeResult, bootstrap_ci, percentile, run_episode
from aegis.eval.tournament_live import run_bonus_arena
from aegis.risk.shield import RiskShield
from aegis.types import BookSnapshot, CancelAckEvent, FillEvent, OrderAckEvent, RejectEvent


def _aggregate(agent: str, results: list[EpisodeResult]) -> dict[str, Any]:
    mean_pnl, lo, hi = bootstrap_ci([r.final_pnl for r in results])
    return {
        "agent": agent,
        "episodes": len(results),
        "mean_pnl": mean_pnl,
        "ci_lo": lo,
        "ci_hi": hi,
        "sharpe": sum(r.sharpe for r in results) / max(1, len(results)),
        "max_dd": max((r.max_drawdown for r in results), default=0.0),
        "max_inv": max((r.max_abs_inv for r in results), default=0),
        "mean_inv": sum(r.mean_abs_inv for r in results) / max(1, len(results)),
        "adverse": sum(r.adverse_cost_mean for r in results) / max(1, len(results)),
        "clamp_rate": sum(r.clamp_rate for r in results) / max(1, len(results)),
    }


def _print_leaderboard(rows: list[dict[str, Any]]) -> None:
    header = (
        f"{'Agent':<16} {'Mean PnL (95% CI)':>26} {'Sharpe':>8} "
        f"{'MaxDD':>8} {'Max/Mean|Q|':>13} {'AdvCost':>8} {'Clamp%':>8}"
    )
    print("\n" + header)
    print("-" * len(header))
    for r in rows:
        pnl_str = f"{r['mean_pnl']:.1f} [{r['ci_lo']:.1f}, {r['ci_hi']:.1f}]"
        inv_str = f"{r['max_inv']}/{r['mean_inv']:.2f}"
        print(
            f"{r['agent']:<16} {pnl_str:>26} {r['sharpe']:>8.2f} "
            f"{r['max_dd']:>8.1f} {inv_str:>13} {r['adverse']:>8.2f} {r['clamp_rate']*100:>7.1f}%"
        )
    print()


def _run_suite(preset: str, seeds: tuple[int, ...], steps: int, save_bench: bool) -> None:
    t0 = time.perf_counter()
    cfg = load_config("config/default.yaml", preset=preset)
    agents = ("aegis_mm", "aegis_no_tox", "aegis_no_adv", "fixed_spread")

    all_results: dict[str, list[EpisodeResult]] = {a: [] for a in agents}
    all_lat: list[float] = []

    for agent in agents:
        for regime in cfg.sim.regimes:
            for seed in seeds:
                res = run_episode(cfg, agent, regime, seed, steps=steps)
                all_results[agent].append(res)
                if agent == "aegis_mm":
                    all_lat.extend(res.latency_us)

    rows = [_aggregate(a, all_results[a]) for a in agents]
    _print_leaderboard(rows)

    sample = all_results["aegis_mm"][0]
    elapsed = time.perf_counter() - t0
    summary: dict[str, Any] = {
        "preset": preset,
        "config_hash": cfg.config_hash,
        "python": platform.python_version(),
        "machine": platform.machine(),
        "seeds": list(seeds),
        "regimes": list(cfg.sim.regimes),
        "steps_per_episode": steps,
        "elapsed_s": round(elapsed, 2),
        "latency_p50_us": percentile(all_lat, 50),
        "latency_p95_us": percentile(all_lat, 95),
        "latency_p99_us": percentile(all_lat, 99),
        "sample_log_hash": sample.event_log_hash,
        "leaderboard": rows,
        "sample_trace": {
            "pnl": sample.pnl_series,
            "inv": sample.inv_series,
            "tox_buy": sample.tox_buy_series,
            "tox_sell": sample.tox_sell_series,
            "decomp": {
                "spread_capture": sample.spread_capture,
                "price_impact": sample.price_impact,
                "fees": sample.total_fees,
            },
        },
    }

    report_path = write_report(summary, "report")
    print(
        f"Elapsed: {elapsed:.2f}s | Latency p50/p95/p99: "
        f"{summary['latency_p50_us']:.1f}/{summary['latency_p95_us']:.1f}/{summary['latency_p99_us']:.1f} µs"
    )
    print(f"Report written to {report_path}")

    if save_bench:
        bench_dir = Path("bench")
        bench_dir.mkdir(parents=True, exist_ok=True)
        out = bench_dir / f"bench_{preset}.json"
        out.write_text(
            json.dumps({k: v for k, v in summary.items() if k != "sample_trace"}, indent=2),
            encoding="utf-8",
        )
        print(f"Benchmark saved to {out}")


def _run_h2h_tournament(preset: str, seeds: tuple[int, ...], steps: int) -> None:
    cfg = load_config("config/default.yaml", preset=preset)
    standings = run_bonus_arena(cfg, seeds=seeds, steps=steps)
    header = (
        f"{'Agent':<15} {'W-L-T':>9} {'Mean PnL (95% CI)':>25} "
        f"{'Sharpe':>8} {'MaxDD':>8} {'Max|Q|':>7} {'Breaches':>9}"
    )
    print("\nBonus Track Live Head-to-Head Arena:")
    print("-" * len(header))
    print(header)
    print("-" * len(header))
    for st in standings:
        wlt = f"{st.wins}-{st.losses}-{st.ties}"
        pnl = f"{st.mean_pnl:.1f} [{st.ci_lo:.1f}, {st.ci_hi:.1f}]"
        print(
            f"{st.agent:<15} {wlt:>9} {pnl:>25} "
            f"{st.mean_sharpe:>8.2f} {st.max_drawdown:>8.1f} {st.max_abs_inv:>7} {st.cap_breaches:>9}"
        )
    print()


def _run_replay(log_path: str, preset: str) -> None:
    cfg = load_config("config/default.yaml", preset=preset)
    events = load_jsonl_events(log_path)
    adapter = TournamentAdapter()
    strategy = AegisStrategy(cfg)
    shield = RiskShield("aegis_mm", cfg.risk)
    quotes_emitted = 0

    for ev in events:
        for ordered in adapter.ingest(ev):
            if isinstance(ordered, OrderAckEvent):
                shield.on_ack(ordered)
            elif isinstance(ordered, CancelAckEvent):
                shield.on_cancel_ack(ordered)
            elif isinstance(ordered, RejectEvent):
                shield.on_reject(ordered)
            elif isinstance(ordered, FillEvent):
                if shield.on_fill(ordered):
                    mid = adapter.last_book.mid if adapter.last_book else None
                    strategy.on_fill(ordered, mid)
            elif isinstance(ordered, BookSnapshot):
                state = adapter.build_state(ordered.ts, shield.position, shield.cash_ticks)
                if state is not None:
                    prop = strategy.step(state)
                    cmds = shield.approve(state, prop)
                    quotes_emitted += len(cmds)

    mark = adapter.last_book.mid if (adapter.last_book and adapter.last_book.mid) else 0.0
    print(
        f"Replay complete: {len(events)} events | {quotes_emitted} commands | "
        f"Position: {shield.position} | PnL: {shield.mark_to_market_pnl(mark):.2f} ticks"
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="aegis", description="AEGIS-MM CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="Run reduced tournament and write report")
    p_run.add_argument("--preset", default="risk_adjusted")

    p_bench = sub.add_parser("bench", help="Run full benchmark suite")
    p_bench.add_argument("--preset", default="risk_adjusted")

    sub.add_parser("report", help="Regenerate report/index.html from report/last_run.json")

    p_rep = sub.add_parser("replay", help="Replay a JSONL event log")
    p_rep.add_argument("--log", required=True)
    p_rep.add_argument("--preset", default="risk_adjusted")

    p_tourn = sub.add_parser("tournament", help="Run head-to-head market-maker tournament")
    p_tourn.add_argument("--preset", default="risk_adjusted")

    args = parser.parse_args()
    cfg = load_config("config/default.yaml", preset=getattr(args, "preset", "risk_adjusted"))

    if args.cmd == "run":
        _run_suite(args.preset, cfg.sim.quick_seeds, steps=600, save_bench=False)
    elif args.cmd == "bench":
        all_seeds = cfg.sim.train_seeds + cfg.sim.heldout_seeds
        _run_suite(args.preset, all_seeds, steps=cfg.sim.steps_per_episode, save_bench=True)
    elif args.cmd == "report":
        data = json.loads(Path("report/last_run.json").read_text(encoding="utf-8"))
        out = write_report(data, "report")
        print(f"Regenerated {out}")
    elif args.cmd == "replay":
        _run_replay(args.log, args.preset)
    elif args.cmd == "tournament":
        _run_h2h_tournament(args.preset, cfg.sim.quick_seeds, steps=600)


if __name__ == "__main__":
    main()
