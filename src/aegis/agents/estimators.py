from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

from aegis.config import StrategyConfig
from aegis.types import BookSnapshot, Side, TradeEvent


@dataclass(slots=True)
class PendingMarkout:
    resolve_ts: int
    side: Side
    mid_at_fill: float


class OnlineEstimators:
    def __init__(self, cfg: StrategyConfig) -> None:
        self.cfg = cfg
        self.sigma: float = cfg.vol_prior_ticks
        self._var: float = cfg.vol_prior_ticks**2
        self._last_mid: float | None = None
        self.jump_cooldown: int = 0
        self.beta0: float = 0.0
        self.beta1: float = 0.0
        c = cfg.rls_init_cov
        self._p00: float = c
        self._p01: float = 0.0
        self._p10: float = 0.0
        self._p11: float = c
        self._prev_features: tuple[float, float] | None = None
        self._signed_flow_ewma: float = 0.0
        self._k_sample_count: float = 0.0
        self._k_obs_sum: float = 0.0
        self.adverse_cost: dict[Side, float] = {
            Side.BUY: cfg.adverse_prior_ticks,
            Side.SELL: cfg.adverse_prior_ticks,
        }
        self._pending_markouts: deque[PendingMarkout] = deque()

    def _clamp(self, val: float, lo: float, hi: float) -> float:
        if not math.isfinite(val):
            return lo
        return max(lo, min(hi, val))

    @property
    def k(self) -> float:
        n = self._k_sample_count
        w = n / (n + self.cfg.k_shrinkage_n)
        empirical = (self._k_obs_sum / n) if n > 0 else self.cfg.k_prior
        raw = (1.0 - w) * self.cfg.k_prior + w * empirical
        return self._clamp(raw, self.cfg.k_min, self.cfg.k_max)

    def update_trades(self, trades: tuple[TradeEvent, ...]) -> None:
        alpha = self.cfg.flow_ewma_alpha
        for tr in trades:
            signed = float(tr.aggressor_side.sign * tr.size)
            self._signed_flow_ewma = (1.0 - alpha) * self._signed_flow_ewma + alpha * signed
            self._k_sample_count += 0.25
            self._k_obs_sum += 0.25 * min(self.cfg.k_max, max(self.cfg.k_min, 0.2 * tr.size))

    def register_own_fill(self, ts: int, side: Side, fill_price: int, mid: float) -> None:
        dist = max(0.5, abs(mid - fill_price))
        self._k_sample_count += 1.0
        self._k_obs_sum += self._clamp(1.0 / dist, self.cfg.k_min, self.cfg.k_max)
        self._pending_markouts.append(
            PendingMarkout(
                resolve_ts=ts + self.cfg.markout_horizon_steps,
                side=side,
                mid_at_fill=mid,
            )
        )

    def update_book(self, ts: int, book: BookSnapshot) -> float | None:
        mid = book.mid
        if mid is None or not math.isfinite(mid):
            return None

        if self.jump_cooldown > 0:
            self.jump_cooldown -= 1

        while self._pending_markouts and self._pending_markouts[0].resolve_ts <= ts:
            pm = self._pending_markouts.popleft()
            price_impact = pm.side.sign * (mid - pm.mid_at_fill)
            adverse = max(0.0, -price_impact)
            a = self.cfg.adverse_ewma_alpha
            updated = (1.0 - a) * self.adverse_cost[pm.side] + a * adverse
            self.adverse_cost[pm.side] = self._clamp(
                updated, self.cfg.adverse_min_ticks, self.cfg.adverse_max_ticks
            )

        if self._last_mid is not None:
            ret = mid - self._last_mid
            if abs(ret) > self.cfg.jump_z_threshold * max(self.sigma, self.cfg.vol_min_ticks):
                self.jump_cooldown = self.cfg.jump_cooldown_steps

            clip = max(self.cfg.vol_clip_mult * self.sigma, self.cfg.vol_clip_floor_ticks)
            clipped_ret = max(-clip, min(clip, ret))
            av = self.cfg.vol_ewma_alpha
            self._var = (1.0 - av) * self._var + av * (clipped_ret * clipped_ret)
            self.sigma = self._clamp(
                math.sqrt(max(0.0, self._var)),
                self.cfg.vol_min_ticks,
                self.cfg.vol_max_ticks,
            )

            if self._prev_features is not None:
                self._rls_update(self._prev_features[0], self._prev_features[1], clipped_ret)

        self._last_mid = mid

        denom = book.bid_size + book.ask_size
        imbalance = (book.bid_size - book.ask_size) / denom if denom > 0 else 0.0
        flow_scaled = math.tanh(self._signed_flow_ewma / 10.0)
        self._prev_features = (imbalance, flow_scaled)

        fair_shift = self.beta0 * imbalance + self.beta1 * flow_scaled
        fair_shift = self._clamp(fair_shift, -self.cfg.rls_beta_clamp, self.cfg.rls_beta_clamp)
        return mid + fair_shift

    def _rls_update(self, x0: float, x1: float, y: float) -> None:
        lam = self.cfg.rls_forgetting
        px0 = self._p00 * x0 + self._p01 * x1
        px1 = self._p10 * x0 + self._p11 * x1
        denom = lam + x0 * px0 + x1 * px1
        if denom <= 1e-9:
            return
        k0 = px0 / denom
        k1 = px1 / denom
        err = y - (self.beta0 * x0 + self.beta1 * x1)

        bmax = self.cfg.rls_beta_clamp
        self.beta0 = self._clamp(self.beta0 + k0 * err, -bmax, bmax)
        self.beta1 = self._clamp(self.beta1 + k1 * err, -bmax, bmax)

        self._p00 = (self._p00 - k0 * px0) / lam
        self._p01 = (self._p01 - k0 * px1) / lam
        self._p10 = (self._p10 - k1 * px0) / lam
        self._p11 = (self._p11 - k1 * px1) / lam
