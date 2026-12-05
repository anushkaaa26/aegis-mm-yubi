from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True, slots=True)
class SimConfig:
    tick_size: int
    initial_mid_ticks: int
    steps_per_episode: int
    order_latency_steps: int
    maker_fee_ticks_per_lot: float
    taker_fee_ticks_per_lot: float
    train_seeds: tuple[int, ...]
    heldout_seeds: tuple[int, ...]
    quick_seeds: tuple[int, ...]
    regimes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RiskConfig:
    position_cap_lots: int
    order_size_cap_lots: int
    max_drawdown_ticks: float
    max_orders_per_window: int
    rate_window_steps: int
    price_band_ticks: int
    stale_feed_steps: int
    unwind_slice_lots: int


@dataclass(frozen=True, slots=True)
class StrategyConfig:
    base_order_size_lots: int
    delta_min_ticks: int
    tau_horizon_steps: float
    markout_horizon_steps: int
    vol_prior_ticks: float
    vol_ewma_alpha: float
    vol_clip_mult: float
    vol_clip_floor_ticks: float
    vol_min_ticks: float
    vol_max_ticks: float
    jump_z_threshold: float
    jump_cooldown_steps: int
    rls_forgetting: float
    rls_init_cov: float
    rls_beta_clamp: float
    flow_ewma_alpha: float
    k_prior: float
    k_shrinkage_n: float
    k_min: float
    k_max: float
    adverse_prior_ticks: float
    adverse_ewma_alpha: float
    adverse_min_ticks: float
    adverse_max_ticks: float
    tox_decay_per_step: float
    tox_cooldown_steps: int
    tox_probation_steps: int
    tox_probation_size_scale: float
    tox_probation_spread_add_ticks: int
    gamma: float
    tox_pull_threshold_ticks: float
    tox_resume_threshold_ticks: float


@dataclass(frozen=True, slots=True)
class AegisConfig:
    preset: str
    sim: SimConfig
    risk: RiskConfig
    strategy: StrategyConfig
    config_hash: str


def load_config(
    path: str | Path = "config/default.yaml",
    preset: str = "risk_adjusted",
) -> AegisConfig:
    raw: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if preset not in raw["presets"]:
        raise ValueError(f"Unknown preset '{preset}'. Available: {list(raw['presets'])}")

    sim_raw = raw["sim"]
    risk_raw = raw["risk"]
    strat_raw = {**raw["strategy"], **raw["presets"][preset]}

    canonical = json.dumps(
        {"preset": preset, "sim": sim_raw, "risk": risk_raw, "strategy": strat_raw},
        sort_keys=True,
        separators=(",", ":"),
    )
    cfg_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]

    return AegisConfig(
        preset=preset,
        sim=SimConfig(
            tick_size=int(sim_raw["tick_size"]),
            initial_mid_ticks=int(sim_raw["initial_mid_ticks"]),
            steps_per_episode=int(sim_raw["steps_per_episode"]),
            order_latency_steps=int(sim_raw["order_latency_steps"]),
            maker_fee_ticks_per_lot=float(sim_raw["maker_fee_ticks_per_lot"]),
            taker_fee_ticks_per_lot=float(sim_raw["taker_fee_ticks_per_lot"]),
            train_seeds=tuple(int(s) for s in sim_raw["train_seeds"]),
            heldout_seeds=tuple(int(s) for s in sim_raw["heldout_seeds"]),
            quick_seeds=tuple(int(s) for s in sim_raw["quick_seeds"]),
            regimes=tuple(str(r) for r in sim_raw["regimes"]),
        ),
        risk=RiskConfig(
            position_cap_lots=int(risk_raw["position_cap_lots"]),
            order_size_cap_lots=int(risk_raw["order_size_cap_lots"]),
            max_drawdown_ticks=float(risk_raw["max_drawdown_ticks"]),
            max_orders_per_window=int(risk_raw["max_orders_per_window"]),
            rate_window_steps=int(risk_raw["rate_window_steps"]),
            price_band_ticks=int(risk_raw["price_band_ticks"]),
            stale_feed_steps=int(risk_raw["stale_feed_steps"]),
            unwind_slice_lots=int(risk_raw["unwind_slice_lots"]),
        ),
        strategy=StrategyConfig(
            base_order_size_lots=int(strat_raw["base_order_size_lots"]),
            delta_min_ticks=int(strat_raw["delta_min_ticks"]),
            tau_horizon_steps=float(strat_raw["tau_horizon_steps"]),
            markout_horizon_steps=int(strat_raw["markout_horizon_steps"]),
            vol_prior_ticks=float(strat_raw["vol_prior_ticks"]),
            vol_ewma_alpha=float(strat_raw["vol_ewma_alpha"]),
            vol_clip_mult=float(strat_raw["vol_clip_mult"]),
            vol_clip_floor_ticks=float(strat_raw["vol_clip_floor_ticks"]),
            vol_min_ticks=float(strat_raw["vol_min_ticks"]),
            vol_max_ticks=float(strat_raw["vol_max_ticks"]),
            jump_z_threshold=float(strat_raw["jump_z_threshold"]),
            jump_cooldown_steps=int(strat_raw["jump_cooldown_steps"]),
            rls_forgetting=float(strat_raw["rls_forgetting"]),
            rls_init_cov=float(strat_raw["rls_init_cov"]),
            rls_beta_clamp=float(strat_raw["rls_beta_clamp"]),
            flow_ewma_alpha=float(strat_raw["flow_ewma_alpha"]),
            k_prior=float(strat_raw["k_prior"]),
            k_shrinkage_n=float(strat_raw["k_shrinkage_n"]),
            k_min=float(strat_raw["k_min"]),
            k_max=float(strat_raw["k_max"]),
            adverse_prior_ticks=float(strat_raw["adverse_prior_ticks"]),
            adverse_ewma_alpha=float(strat_raw["adverse_ewma_alpha"]),
            adverse_min_ticks=float(strat_raw["adverse_min_ticks"]),
            adverse_max_ticks=float(strat_raw["adverse_max_ticks"]),
            tox_decay_per_step=float(strat_raw["tox_decay_per_step"]),
            tox_cooldown_steps=int(strat_raw["tox_cooldown_steps"]),
            tox_probation_steps=int(strat_raw["tox_probation_steps"]),
            tox_probation_size_scale=float(strat_raw["tox_probation_size_scale"]),
            tox_probation_spread_add_ticks=int(strat_raw["tox_probation_spread_add_ticks"]),
            gamma=float(strat_raw["gamma"]),
            tox_pull_threshold_ticks=float(strat_raw["tox_pull_threshold_ticks"]),
            tox_resume_threshold_ticks=float(strat_raw["tox_resume_threshold_ticks"]),
        ),
        config_hash=cfg_hash,
    )
