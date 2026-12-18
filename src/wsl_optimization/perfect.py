from dataclasses import dataclass

from wsl_optimization.errors import DataError
from wsl_optimization.picks import Lineup, best_expected_lineup
from wsl_optimization.season import Event, Season, app_rounded
from wsl_optimization.tiers import EventTiers, event_tiers

POWER = "power"


@dataclass(frozen=True)
class PerfectTeam:
    event: Event
    lineup: Lineup
    tiers: EventTiers
    surfer_points: dict[str, float]
    total: float
    team_totals: dict[str, float]

    def ranked_tier(self, gender: str, tier: str, genders: dict[str, str]) -> list[str]:
        pool = [s for s, t in self.tiers.tiers.items() if t == tier and genders[s] == gender]
        return sorted(pool, key=lambda s: (-self.surfer_points.get(s, 0.0), s))


@dataclass(frozen=True)
class Shortfall:
    gender: str
    tier: str
    picked: list[str]
    best: list[str]
    points_lost: float


def perfect_team(season: Season, event: Event) -> PerfectTeam:
    """Find the legal lineup that scores the most points from the event's results so far."""
    if event.bracket is None:
        raise DataError(f"{event.event_id} has no heats.csv yet")
    known = event_tiers(season, event)
    if not known.tiers:
        raise DataError(f"{event.event_id} has no tiers: add its field.csv, or ranking_points.csv for the season")
    points = event.points_so_far()
    settings = season.settings
    lineup = best_expected_lineup(points, known.tiers, season.surfers.genders, per_tier=settings.picks_per_tier)
    return PerfectTeam(
        event=event,
        lineup=lineup,
        tiers=known,
        surfer_points=points,
        total=_event_points(lineup.weights(settings.power_surfer_weight), points, event.config.multiplier),
        team_totals=event.team_points_so_far(),
    )


def shortfalls(season: Season, perfect: PerfectTeam, weights: dict[str, int]) -> list[Shortfall]:
    """Split the points a team's picks fell short of the perfect team by tier and by power surfer."""
    genders = season.surfers.genders
    power_weight = season.settings.power_surfer_weight
    multiplier = perfect.event.config.multiplier
    points = perfect.surfer_points

    def total(surfers: list[str]) -> float:
        return sum(points.get(s, 0.0) for s in surfers)

    rows: list[Shortfall] = []
    for gender, best_picks in perfect.lineup.surfers.items():
        mine = [s for s in weights if genders[s] == gender]
        tiers = sorted({perfect.tiers.tiers[s] for s in best_picks} | {perfect.tiers.tiers.get(s, "?") for s in mine})
        for tier in tiers:
            picked = [s for s in mine if perfect.tiers.tiers.get(s, "?") == tier]
            best = [s for s in best_picks if perfect.tiers.tiers[s] == tier]
            rows.append(Shortfall(gender, tier, picked, best, multiplier * (total(best) - total(picked))))
        my_power = [s for s in mine if weights[s] == power_weight]
        best_power = [perfect.lineup.power[gender]]
        extra = (power_weight - 1) * multiplier
        rows.append(Shortfall(gender, POWER, my_power, best_power, extra * (total(best_power) - total(my_power))))
    return rows


def _event_points(weights: dict[str, int], points: dict[str, float], multiplier: float) -> float:
    return app_rounded(multiplier * sum(w * points.get(s, 0.0) for s, w in weights.items()))
