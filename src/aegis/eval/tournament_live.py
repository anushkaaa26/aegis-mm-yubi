from __future__ import annotations

from dataclasses import dataclass

from aegis.config import AegisConfig
from aegis.eval.runner import EpisodeResult, bootstrap_ci, run_head_to_head


@dataclass(slots=True)
class ArenaStanding:
    agent: str
    wins: int
    losses: int
    ties: int
    mean_pnl: float
    ci_lo: float
    ci_hi: float
    mean_sharpe: float
    max_drawdown: float
    max_abs_inv: int
    cap_breaches: int


def run_bonus_arena(
    config: AegisConfig,
    competitors: tuple[str, ...] = ("aegis_mm", "aegis_no_tox", "aegis_no_adv", "fixed_spread"),
    seeds: tuple[int, ...] | None = None,
    steps: int = 600,
) -> list[ArenaStanding]:
    """Run head-to-head Bonus Track matchups across regimes/seeds and rank agents."""
    eval_seeds = seeds if seeds is not None else config.sim.quick_seeds
    pnl_by_agent: dict[str, list[float]] = {c: [] for c in competitors}
    sharpe_by_agent: dict[str, list[float]] = {c: [] for c in competitors}
    dd_by_agent: dict[str, float] = {c: 0.0 for c in competitors}
    inv_by_agent: dict[str, int] = {c: 0 for c in competitors}
    breaches_by_agent: dict[str, int] = {c: 0 for c in competitors}
    wins: dict[str, int] = {c: 0 for c in competitors}
    losses: dict[str, int] = {c: 0 for c in competitors}
    ties: dict[str, int] = {c: 0 for c in competitors}

    cap = config.risk.position_cap_lots
    for regime in config.sim.regimes:
        for seed in eval_seeds:
            outcomes: dict[str, EpisodeResult] = run_head_to_head(
                config, competitors, regime, seed, steps=steps
            )
            for c, res in outcomes.items():
                pnl_by_agent[c].append(res.final_pnl)
                sharpe_by_agent[c].append(res.sharpe)
                dd_by_agent[c] = max(dd_by_agent[c], res.max_drawdown)
                inv_by_agent[c] = max(inv_by_agent[c], res.max_abs_inv)
                if res.max_abs_inv > cap:
                    breaches_by_agent[c] += 1

            for i, a in enumerate(competitors):
                for b in competitors[i + 1 :]:
                    pa, pb = outcomes[a].final_pnl, outcomes[b].final_pnl
                    if pa > pb:
                        wins[a] += 1
                        losses[b] += 1
                    elif pb > pa:
                        wins[b] += 1
                        losses[a] += 1
                    else:
                        ties[a] += 1
                        ties[b] += 1

    standings: list[ArenaStanding] = []
    for c in competitors:
        mean_p, lo, hi = bootstrap_ci(pnl_by_agent[c])
        mean_s = sum(sharpe_by_agent[c]) / max(1, len(sharpe_by_agent[c]))
        standings.append(
            ArenaStanding(
                agent=c,
                wins=wins[c],
                losses=losses[c],
                ties=ties[c],
                mean_pnl=mean_p,
                ci_lo=lo,
                ci_hi=hi,
                mean_sharpe=mean_s,
                max_drawdown=dd_by_agent[c],
                max_abs_inv=inv_by_agent[c],
                cap_breaches=breaches_by_agent[c],
            )
        )

    standings.sort(key=lambda x: (x.wins - x.losses, x.mean_sharpe, x.mean_pnl), reverse=True)
    return standings
