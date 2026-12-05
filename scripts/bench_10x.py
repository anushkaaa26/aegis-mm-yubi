from __future__ import annotations

import time

from aegis.agents.strategy import AegisStrategy
from aegis.config import load_config
from aegis.risk.shield import RiskShield
from aegis.types import BookLevel, BookSnapshot, MarketState


def main() -> None:
    cfg = load_config("config/default.yaml", "risk_adjusted")
    strat = AegisStrategy(cfg)
    shield = RiskShield("aegis_mm", cfg.risk)
    book = BookSnapshot(1, 1, (BookLevel(9999, 10),), (BookLevel(10001, 10),))

    n_steps = 10_000
    t0 = time.perf_counter()
    for i in range(1, n_steps + 1):
        st = MarketState(ts=i, seq=i, book=book, position=0, cash_ticks=0.0, last_book_ts=i)
        prop = strat.step(st)
        shield.approve(st, prop)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    print(f"Processed {n_steps} strategy+shield steps in {elapsed_ms:.2f} ms ({elapsed_ms/n_steps*1000:.2f} us/step)")


if __name__ == "__main__":
    main()
