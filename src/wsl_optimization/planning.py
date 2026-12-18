from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from wsl_optimization.errors import DataError
from wsl_optimization.forecast import EventDraw, event_draw
from wsl_optimization.picks import ChanceLineup, Lineup, best_chance_lineup, best_expected_lineup
from wsl_optimization.ratings import combine, form_ratings
from wsl_optimization.season import Event, Season, bracket_history
from wsl_optimization.simulate import ScoreDistribution, finishing_places, score_distributions, simulate_event


@dataclass(frozen=True)
class ScoreModel:
    distributions: dict[str, ScoreDistribution]
    ratings: dict[str, float]


@dataclass(frozen=True)
class LineupPlan:
    draw: EventDraw
    model: ScoreModel
    surfers: list[str]
    points: np.ndarray
    expected: dict[str, float]
    by_points: Lineup
    chance: ChanceLineup | None
    base: dict[str, float] | None
    rival_picks: dict[str, dict[str, int]]
    unknown_rivals: list[str]


def score_model(data_dir: Path, season: Season, event: Event, *, coin_flip: bool) -> ScoreModel:
    history = bracket_history(data_dir, season, event)
    settings = season.settings
    distributions = score_distributions(history, settings.min_recent_scores, settings.score_prior)
    if coin_flip:
        return ScoreModel(distributions, {})
    form = form_ratings(history, prior_heats=settings.rating_prior_heats, event_decay=settings.rating_event_decay)
    return ScoreModel(distributions, combine(form, event.adjustments))


def simulate_surfer_points(
    season: Season, event: Event, draw: EventDraw, model: ScoreModel, *, sims: int, seed: int
) -> tuple[list[str], np.ndarray]:
    """Simulate each surfer's total event points, counting what they have already scored."""
    sim = simulate_event(
        draw.bracket.pending_heats(),
        draw.bracket.pending_byes(),
        season.surfers.genders,
        model.distributions,
        max_heat_score=season.settings.max_heat_score,
        sims=sims,
        rng=np.random.default_rng(seed),
        ratings=model.ratings,
    )
    so_far = event.points_so_far()
    return sim.surfers, sim.points + np.array([so_far.get(s, 0.0) for s in sim.surfers])


def plan_lineups(
    data_dir: Path,
    season: Season,
    event: Event,
    team: str,
    *,
    place: int | None,
    sims: int,
    seed: int,
    scenarios: int,
    time_limit: float,
    coin_flip: bool,
) -> LineupPlan:
    """Choose the most-expected-points lineup and, given a target place, the lineup most likely to reach it."""
    draw = event_draw(season, event)
    if not draw.tiers:
        raise ValueError(f"{event.event_id} needs a field.csv with each surfer's tier")
    model = score_model(data_dir, season, event, coin_flip=coin_flip)
    surfers, points = simulate_surfer_points(season, event, draw, model, sims=sims, seed=seed)
    expected = dict(zip(surfers, points.mean(axis=0), strict=True))
    settings = season.settings
    by_points = best_expected_lineup(expected, draw.tiers, season.surfers.genders, per_tier=settings.picks_per_tier)

    rivals = [t for t in season.teams if t != team]
    known_picks = event.picks or season.latest_picks_before(event)
    chalk = by_points.weights(settings.power_surfer_weight)
    plan = LineupPlan(
        draw=draw,
        model=model,
        surfers=surfers,
        points=points,
        expected=expected,
        by_points=by_points,
        chance=None,
        base=season.standings_before_event(event) if season.has_standings_before(event) else None,
        rival_picks={r: known_picks[r] if r in known_picks else chalk for r in rivals},
        unknown_rivals=[r for r in rivals if r not in known_picks],
    )
    if place is None:
        return plan
    chance = best_chance(
        season, event, plan, team, place=place, scenarios=scenarios, seed=seed + 1, time_limit=time_limit
    )
    return replace(plan, chance=chance)


def known_standings(plan: LineupPlan, event: Event) -> dict[str, float]:
    if plan.base is None:
        raise DataError(
            f"standings.csv doesn't hold the league totals before {event.event_id}, so chances can't be worked out"
        )
    return plan.base


def best_chance(
    season: Season,
    event: Event,
    plan: LineupPlan,
    team: str,
    *,
    place: int,
    scenarios: int,
    seed: int,
    time_limit: float,
) -> ChanceLineup:
    """Search for the lineup that reaches `place` in the most freshly simulated scenarios."""
    base = known_standings(plan, event)
    surfers, points = simulate_surfer_points(season, event, plan.draw, plan.model, sims=scenarios, seed=seed)
    assert surfers == plan.surfers
    rivals = list(plan.rival_picks)
    weights = np.array([[plan.rival_picks[r].get(s, 0) for s in surfers] for r in rivals], dtype=float)
    rival_totals = np.array([base[r] for r in rivals]) + event.config.multiplier * points @ weights.T
    settings = season.settings
    return best_chance_lineup(
        points,
        surfers,
        plan.draw.tiers,
        season.surfers.genders,
        rival_totals,
        my_base=base[team],
        multiplier=event.config.multiplier,
        per_tier=settings.picks_per_tier,
        power_weight=settings.power_surfer_weight,
        place=place,
        time_limit=time_limit,
    )


def chance_of_place(
    points: np.ndarray,
    surfers: list[str],
    base: dict[str, float],
    picks: dict[str, dict[str, int]],
    team: str,
    place: int,
    multiplier: float,
) -> float:
    teams = list(base)
    weights = np.array([[picks.get(t, {}).get(s, 0) for s in surfers] for t in teams], dtype=float)
    totals = np.array([base[t] for t in teams]) + multiplier * points @ weights.T
    return float(np.mean(finishing_places(totals)[:, teams.index(team)] <= place))
