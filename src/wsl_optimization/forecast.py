from dataclasses import dataclass

import numpy as np

from wsl_optimization.bracket import Bracket, parse_heats
from wsl_optimization.picks import best_expected_lineup
from wsl_optimization.scaffold import seeded_draw
from wsl_optimization.season import Event, Season
from wsl_optimization.simulate import (
    EventSimulation,
    LeagueSimulation,
    ScoreDistribution,
    finishing_places,
    simulate_event,
)
from wsl_optimization.tiers import event_tiers


@dataclass(frozen=True)
class EventDraw:
    event: Event
    bracket: Bracket
    tiers: dict[str, str]
    generated: bool
    guessed: frozenset[str] = frozenset()


def event_draw(season: Season, event: Event) -> EventDraw:
    if event.bracket is not None:
        known = event_tiers(season, event)
        return EventDraw(event, event.bracket, known.tiers, generated=False, guessed=known.guessed)
    rows, tiers = seeded_draw(season, event)
    return EventDraw(event, parse_heats(rows, season.surfers.genders), tiers, generated=True)


def forecast_season(
    season: Season,
    current: Event,
    distributions: dict[str, ScoreDistribution],
    ratings: dict[str, float],
    *,
    sims: int,
    rng: np.random.Generator,
    optimise_for: str | None,
) -> tuple[LeagueSimulation, list[EventDraw]]:
    """Simulate the rest of the current event and every later event, carrying totals to the end of the season."""
    if current.picks is None:
        raise ValueError(f"{current.event_id} needs a picks.json to forecast from it")
    teams = season.teams
    totals = np.tile(np.array([season.current_totals(current)[t] for t in teams]), (sims, 1))
    current_sim = _simulate(season, current.bracket, distributions, ratings, sims, rng)
    totals += _team_points(current_sim, current.picks, teams, current.config.multiplier)

    assumed = season.latest_picks_before(current) | current.picks
    later = season.events[season.events.index(current) + 1 :]
    draws = [event_draw(season, event) for event in later]
    for draw in draws:
        adjusted = ratings | {s: ratings.get(s, 0.0) + p for s, p in draw.event.adjustments.items()}
        sim = _simulate(season, draw.bracket, distributions, adjusted, sims, rng)
        picks = dict(draw.event.picks or assumed)
        if optimise_for is not None and draw.event.picks is None:
            expected = dict(zip(sim.surfers, sim.points.mean(axis=0), strict=True))
            lineup = best_expected_lineup(
                expected, draw.tiers, season.surfers.genders, per_tier=season.settings.picks_per_tier
            )
            picks[optimise_for] = lineup.weights(season.settings.power_surfer_weight)
        totals += _team_points(sim, picks, teams, draw.event.config.multiplier)

    return (
        LeagueSimulation(
            teams=teams,
            final_totals=totals,
            places=finishing_places(totals),
            heat_winners={heat_id: current_sim.winners(heat_id) for heat_id in current_sim.finish},
        ),
        draws,
    )


def _simulate(
    season: Season,
    bracket: Bracket | None,
    distributions: dict[str, ScoreDistribution],
    ratings: dict[str, float],
    sims: int,
    rng: np.random.Generator,
) -> EventSimulation:
    assert bracket is not None
    return simulate_event(
        bracket.pending_heats(),
        bracket.pending_byes(),
        season.surfers.genders,
        distributions,
        max_heat_score=season.settings.max_heat_score,
        sims=sims,
        rng=rng,
        ratings=ratings,
    )


def _team_points(sim: EventSimulation, picks: dict[str, dict[str, int]], teams: list[str], multiplier: float):
    weights = np.array([[picks.get(t, {}).get(s, 0) for s in sim.surfers] for t in teams], dtype=float)
    return multiplier * sim.points @ weights.T
