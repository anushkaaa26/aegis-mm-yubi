from __future__ import annotations

import random
from dataclasses import dataclass

from aegis.types import BookSnapshot, OrderAction, OrderCommand, Side


@dataclass(frozen=True, slots=True)
class RegimeParams:
    name: str
    drift_vol: float
    jump_prob: float
    jump_size_ticks: int
    informed_prob: float
    sniper_prob: float
    momentum_prob: float
    undercut_prob: float


REGIMES: dict[str, RegimeParams] = {
    "calm_balanced": RegimeParams("calm_balanced", 0.8, 0.002, 4, 0.10, 0.05, 0.08, 0.12),
    "high_vol_informed": RegimeParams("high_vol_informed", 2.2, 0.008, 6, 0.35, 0.15, 0.15, 0.15),
    "sniper_jump": RegimeParams("sniper_jump", 1.2, 0.025, 10, 0.20, 0.45, 0.10, 0.10),
    "toxic_trend": RegimeParams("toxic_trend", 1.5, 0.010, 5, 0.45, 0.20, 0.35, 0.20),
    "out_of_model_storm": RegimeParams("out_of_model_storm", 2.8, 0.030, 12, 0.50, 0.35, 0.30, 0.25),
}


class OpponentZoo:
    def __init__(self, seed: int, regime_name: str, initial_mid: int) -> None:
        self.regime = REGIMES[regime_name]
        self.true_value: float = float(initial_mid)
        self._last_jump: int = 0
        self._order_seq: int = 0
        self._bg_orders: list[str] = []
        self.rng_world = random.Random(seed * 1009 + 1)
        self.rng_noise = random.Random(seed * 1009 + 2)
        self.rng_informed = random.Random(seed * 1009 + 3)
        self.rng_sniper = random.Random(seed * 1009 + 4)
        self.rng_momentum = random.Random(seed * 1009 + 5)
        self.rng_undercut = random.Random(seed * 1009 + 6)
        self._recent_move: float = 0.0

    def _oid(self, prefix: str) -> str:
        self._order_seq += 1
        return f"{prefix}-{self._order_seq:07d}"

    def step_world(self) -> float:
        shock = self.rng_world.gauss(0.0, self.regime.drift_vol)
        jump = 0
        if self.rng_world.random() < self.regime.jump_prob:
            direction = 1 if self.rng_world.random() < 0.5 else -1
            jump = direction * self.regime.jump_size_ticks
        self._last_jump = jump
        delta = shock + jump
        self._recent_move = 0.7 * self._recent_move + 0.3 * delta
        self.true_value = max(100.0, self.true_value + delta)
        return self.true_value

    def generate_orders(self, book: BookSnapshot) -> list[OrderCommand]:
        cmds: list[OrderCommand] = []
        tv = round(self.true_value)

        for oid in self._bg_orders:
            cmds.append(OrderCommand(oid, "bg_lp", OrderAction.CANCEL, Side.BUY))
        self._bg_orders.clear()
        for level in (2, 4, 6):
            b_oid = self._oid("bgb")
            a_oid = self._oid("bga")
            self._bg_orders.extend((b_oid, a_oid))
            cmds.append(OrderCommand(b_oid, "bg_lp", OrderAction.NEW, Side.BUY, tv - level, 6))
            cmds.append(OrderCommand(a_oid, "bg_lp", OrderAction.NEW, Side.SELL, tv + level, 6))

        if self.rng_noise.random() < 0.55:
            side = Side.BUY if self.rng_noise.random() < 0.5 else Side.SELL
            px = tv + 5 if side is Side.BUY else tv - 5
            sz = self.rng_noise.randint(1, 3)
            cmds.append(OrderCommand(self._oid("noise"), "noise", OrderAction.NEW, side, px, sz))

        if self.rng_informed.random() < self.regime.informed_prob and book.mid is not None:
            edge = self.true_value - book.mid
            if abs(edge) >= 1.0:
                side = Side.BUY if edge > 0 else Side.SELL
                px = tv + 3 if side is Side.BUY else tv - 3
                sz = self.rng_informed.randint(2, 4)
                cmds.append(OrderCommand(self._oid("inf"), "informed", OrderAction.NEW, side, px, sz))

        if self._last_jump != 0 and self.rng_sniper.random() < self.regime.sniper_prob:
            side = Side.BUY if self._last_jump > 0 else Side.SELL
            px = tv + 8 if side is Side.BUY else tv - 8
            cmds.append(OrderCommand(self._oid("snip"), "sniper", OrderAction.NEW, side, px, 5))

        if abs(self._recent_move) > 1.2 and self.rng_momentum.random() < self.regime.momentum_prob:
            side = Side.BUY if self._recent_move > 0 else Side.SELL
            px = tv + 4 if side is Side.BUY else tv - 4
            cmds.append(OrderCommand(self._oid("mom"), "momentum", OrderAction.NEW, side, px, 2))

        if (
            self.rng_undercut.random() < self.regime.undercut_prob
            and book.best_bid is not None
            and book.best_ask is not None
            and book.best_ask - book.best_bid >= 3
        ):
            side = Side.BUY if self.rng_undercut.random() < 0.5 else Side.SELL
            px = book.best_bid + 1 if side is Side.BUY else book.best_ask - 1
            cmds.append(OrderCommand(self._oid("uc"), "undercutter", OrderAction.NEW, side, px, 1))

        return cmds
