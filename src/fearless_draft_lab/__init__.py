"""Fearless Draft Lab — Bo5 Fearless draft simulator, pool-depth planner,
and opponent tendency engine for League of Legends pro play.

Built for the Cloud9 x JetBrains "Sky's The Limit" hackathon (Category 2)
by Swarnnim Agnihotri. Zero-cost, local-first, Python standard library only.
"""
from .champions import ChampionCatalog
from .engine import (DRAFT_SEQUENCE, DraftError, FearlessMode, GameState,
                     IllegalPickError, SelectionMode, SeriesState)
from .planner import series_plan, team_pool_from_tendencies
from .simulator import simulate_series
from .tendencies import TendencyEngine

__version__ = "0.1.0"
__all__ = [
    "ChampionCatalog", "DRAFT_SEQUENCE", "DraftError", "FearlessMode",
    "GameState", "IllegalPickError", "SelectionMode", "SeriesState",
    "TendencyEngine", "series_plan", "simulate_series",
    "team_pool_from_tendencies",
]
