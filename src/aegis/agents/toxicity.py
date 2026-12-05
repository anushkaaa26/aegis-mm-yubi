from __future__ import annotations

from dataclasses import dataclass

from aegis.config import StrategyConfig
from aegis.types import Side, ToxicityState


@dataclass(slots=True)
class SideToxicity:
    state: ToxicityState = ToxicityState.NORMAL
    score: float = 0.0
    cooldown_left: int = 0
    probation_left: int = 0


class ToxicityMachine:
    def __init__(self, cfg: StrategyConfig) -> None:
        self.cfg = cfg
        self.sides: dict[Side, SideToxicity] = {
            Side.BUY: SideToxicity(score=cfg.adverse_prior_ticks),
            Side.SELL: SideToxicity(score=cfg.adverse_prior_ticks),
        }

    def step(self, adverse_cost: dict[Side, float]) -> None:
        prior = self.cfg.adverse_prior_ticks
        decay = self.cfg.tox_decay_per_step

        for side in (Side.BUY, Side.SELL):
            st = self.sides[side]
            target = max(adverse_cost[side], prior)
            if st.state is ToxicityState.PULLED:
                st.score = max(prior, st.score * (1.0 - decay) + prior * decay)
            else:
                st.score = max(
                    prior,
                    0.5 * (st.score * (1.0 - decay) + prior * decay) + 0.5 * target,
                )

            if st.state is ToxicityState.NORMAL:
                if st.score >= self.cfg.tox_pull_threshold_ticks:
                    st.state = ToxicityState.PULLED
                    st.cooldown_left = self.cfg.tox_cooldown_steps
            elif st.state is ToxicityState.PULLED:
                if st.cooldown_left > 0:
                    st.cooldown_left -= 1
                if st.cooldown_left == 0 and st.score <= self.cfg.tox_resume_threshold_ticks:
                    st.state = ToxicityState.PROBATION
                    st.probation_left = self.cfg.tox_probation_steps
            elif st.state is ToxicityState.PROBATION:
                if st.score >= self.cfg.tox_pull_threshold_ticks:
                    st.state = ToxicityState.PULLED
                    st.cooldown_left = self.cfg.tox_cooldown_steps
                else:
                    st.probation_left -= 1
                    if st.probation_left <= 0:
                        st.state = ToxicityState.NORMAL
