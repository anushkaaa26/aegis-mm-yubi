from __future__ import annotations

import math

from aegis.agents.estimators import OnlineEstimators
from aegis.agents.toxicity import ToxicityMachine
from aegis.config import AegisConfig
from aegis.types import FillEvent, MarketState, ProposedQuotes, Side, ToxicityState


class AegisStrategy:
    """Deterministic adverse-selection-aware market-making strategy."""

    def __init__(
        self,
        config: AegisConfig,
        enable_toxicity: bool = True,
        enable_adverse_charge: bool = True,
    ) -> None:
        self.cfg = config.strategy
        self.net_fee = config.sim.maker_fee_ticks_per_lot
        self.enable_toxicity = enable_toxicity
        self.enable_adverse_charge = enable_adverse_charge
        self.estimators = OnlineEstimators(self.cfg)
        self.toxicity = ToxicityMachine(self.cfg)

    def on_fill(self, fill: FillEvent, mid: float | None) -> None:
        if mid is not None and math.isfinite(mid):
            self.estimators.register_own_fill(fill.ts, fill.side, fill.price, mid)

    def step(self, state: MarketState) -> ProposedQuotes:
        if not state.feed_healthy or state.book.is_crossed_or_locked:
            return ProposedQuotes(None, 0, None, 0, cancel_all=True, reason="unhealthy_book")

        self.estimators.update_trades(state.recent_trades)
        fair_value = self.estimators.update_book(state.ts, state.book)
        if fair_value is None or not math.isfinite(fair_value):
            return ProposedQuotes(None, 0, None, 0, cancel_all=True, reason="invalid_fair_value")

        if self.enable_toxicity:
            self.toxicity.step(self.estimators.adverse_cost)

        if self.estimators.jump_cooldown > 0:
            return ProposedQuotes(None, 0, None, 0, cancel_all=True, reason="jump_cooldown")

        q = float(state.position)
        gamma = self.cfg.gamma
        sigma = self.estimators.sigma
        tau = self.cfg.tau_horizon_steps
        k = self.estimators.k

        reservation = fair_value - q * gamma * (sigma * sigma) * tau
        as_half = 0.5 * gamma * (sigma * sigma) * tau + (1.0 / gamma) * math.log(1.0 + gamma / k)

        bid_price, bid_size = self._quote_side(Side.BUY, reservation, as_half)
        ask_price, ask_size = self._quote_side(Side.SELL, reservation, as_half)

        # Post-only passive guard: never cross the opposing touch as a taker
        if bid_price is not None and state.book.best_ask is not None:
            bid_price = min(bid_price, state.book.best_ask - 1)
        if ask_price is not None and state.book.best_bid is not None:
            ask_price = max(ask_price, state.book.best_bid + 1)

        if bid_price is not None and ask_price is not None and bid_price >= ask_price:
            mid_int = round(reservation)
            bid_price = mid_int - 1
            ask_price = mid_int + 1

        return ProposedQuotes(
            bid_price=bid_price,
            bid_size=bid_size,
            ask_price=ask_price,
            ask_size=ask_size,
            cancel_all=False,
            reason="ok",
        )

    def _quote_side(
        self, side: Side, reservation: float, as_half: float
    ) -> tuple[int | None, int]:
        tox = self.toxicity.sides[side]
        if self.enable_toxicity and tox.state is ToxicityState.PULLED:
            return None, 0

        extra_spread = (
            self.cfg.tox_probation_spread_add_ticks
            if (self.enable_toxicity and tox.state is ToxicityState.PROBATION)
            else 0
        )
        size_scale = (
            self.cfg.tox_probation_size_scale
            if (self.enable_toxicity and tox.state is ToxicityState.PROBATION)
            else 1.0
        )
        size = max(1, int(round(self.cfg.base_order_size_lots * size_scale)))

        adv_charge = self.estimators.adverse_cost[side] if self.enable_adverse_charge else 0.0
        half_spread = max(
            float(self.cfg.delta_min_ticks),
            as_half + self.net_fee + adv_charge + extra_spread,
        )

        price = math.floor(reservation - half_spread) if side is Side.BUY else math.ceil(reservation + half_spread)
        if price <= 0:
            return None, 0
        return int(price), size


class FixedSpreadBaseline:
    def __init__(self, half_spread_ticks: int = 2, size: int = 2) -> None:
        self.half_spread = half_spread_ticks
        self.size = size

    def on_fill(self, fill: FillEvent, mid: float | None) -> None:
        return None

    def step(self, state: MarketState) -> ProposedQuotes:
        mid = state.book.mid
        if not state.feed_healthy or state.book.is_crossed_or_locked or mid is None:
            return ProposedQuotes(None, 0, None, 0, cancel_all=True, reason="unhealthy_book")
        return ProposedQuotes(
            bid_price=math.floor(mid - self.half_spread),
            bid_size=self.size,
            ask_price=math.ceil(mid + self.half_spread),
            ask_size=self.size,
            cancel_all=False,
            reason="baseline",
        )
