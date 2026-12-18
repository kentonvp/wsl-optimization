from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from wsl_optimization.errors import DataError
from wsl_optimization.planning import LineupPlan, chance_of_place, known_standings, score_model
from wsl_optimization.season import Event, Season, app_rounded
from wsl_optimization.simulate import simulate_event


@dataclass(frozen=True)
class LineupResult:
    label: str
    weights: dict[str, int]
    chance_vs_assumed: float
    chance_vs_real: float | None
    event_points: float
    total_now: float
    place_now: int
    chance_from_here: float | None


def pre_lock_view(season: Season, event: Event) -> tuple[Season, Event]:
    """Rebuild the season as it stood when `event`'s teams locked."""
    if event.bracket is None:
        raise DataError(f"{event.event_id} has no heats.csv to backtest")
    if event.earlier_scores:
        raise DataError(
            f"{event.event_id}'s heats.csv doesn't start at round 1 (it has earlier_round_scores.csv), "
            "so its draw would reveal results"
        )
    drawn = replace(
        event, bracket=event.bracket.as_drawn(), picks=None, earlier_scores={}, adjustments={}, app_event_points={}
    )
    index = season.events.index(event)
    return replace(season, events=[*season.events[:index], drawn]), drawn


def judge_lineups(
    data_dir: Path,
    season: Season,
    event: Event,
    plan: LineupPlan,
    lineups: dict[str, dict[str, int]],
    team: str,
    *,
    place: int,
    sims: int,
    seed: int,
) -> list[LineupResult]:
    """Score each lineup against the real picks and results, after the lineups have been chosen."""
    multiplier = event.config.multiplier
    real_picks = event.picks or {}
    before = season.standings_before_event(event)
    so_far = event.points_so_far()

    def event_points(weights: dict[str, int]) -> float:
        return app_rounded(multiplier * sum(w * so_far.get(s, 0.0) for s, w in weights.items()))

    from_here = None
    assert event.bracket is not None
    if not event.bracket.is_complete:
        model = score_model(data_dir, season, event, coin_flip=False)
        sim = simulate_event(
            event.bracket.pending_heats(),
            event.bracket.pending_byes(),
            season.surfers.genders,
            model.distributions,
            max_heat_score=season.settings.max_heat_score,
            sims=sims,
            rng=np.random.default_rng(seed),
            ratings=model.ratings,
        )
        from_here = sim

    results = []
    for label, weights in lineups.items():
        picks = {**real_picks, team: weights}
        now = {t: before[t] + event_points(picks.get(t, {})) for t in before}
        chance_from_here = None
        if from_here is not None:
            chance_from_here = chance_of_place(from_here.points, from_here.surfers, now, picks, team, place, multiplier)
        results.append(
            LineupResult(
                label=label,
                weights=weights,
                chance_vs_assumed=chance_of_place(
                    plan.points,
                    plan.surfers,
                    known_standings(plan, event),
                    {**plan.rival_picks, team: weights},
                    team,
                    place,
                    multiplier,
                ),
                chance_vs_real=chance_of_place(
                    plan.points, plan.surfers, known_standings(plan, event), picks, team, place, multiplier
                )
                if real_picks
                else None,
                event_points=event_points(weights),
                total_now=now[team],
                place_now=1 + sum(total > now[team] for total in now.values()),
                chance_from_here=chance_from_here,
            )
        )
    return results
