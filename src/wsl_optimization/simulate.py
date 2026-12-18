from dataclasses import dataclass, replace

import numpy as np

from wsl_optimization.bracket import Bracket, Feed, PendingBye, PendingHeat

MIN_SCORES_TO_FIT = 2
CALIBRATION_DRAWS = 200_000


@dataclass(frozen=True)
class ScoreDistribution:
    mean: float
    sd: float
    sample_size: int

    def beta_params(self, max_heat_score: float) -> tuple[float, float]:
        """Return the beta shape parameters that give this mean and sd once scaled to [0, max_heat_score]."""
        mean = self.mean / max_heat_score
        variance = (self.sd / max_heat_score) ** 2
        if not (0 < mean < 1 and 0 < variance < mean * (1 - mean)):
            raise ValueError(
                f"no beta distribution on [0, {max_heat_score:g}] has mean {self.mean:.2f} and sd {self.sd:.2f}"
            )
        concentration = mean * (1 - mean) / variance - 1
        return mean * concentration, (1 - mean) * concentration

    def shifted(self, points: float) -> "ScoreDistribution":
        return replace(self, mean=self.mean + points)


@dataclass(frozen=True)
class EventSimulation:
    surfers: list[str]
    points: np.ndarray
    finish: dict[str, np.ndarray]
    finish_scores: dict[str, np.ndarray] | None = None

    def winners(self, heat_id: str) -> np.ndarray:
        return np.array(self.surfers)[self.finish[heat_id][:, 0]]


@dataclass(frozen=True)
class LeagueSimulation:
    teams: list[str]
    final_totals: np.ndarray
    places: np.ndarray
    heat_winners: dict[str, np.ndarray]


@dataclass(frozen=True)
class WinnerOutcome:
    surfer: str
    win_share: float
    target_chance: float


@dataclass(frozen=True)
class HeatImpact:
    heat_id: str
    outcomes: list[WinnerOutcome]

    @property
    def swing(self) -> float:
        chances = [outcome.target_chance for outcome in self.outcomes]
        return max(chances) - min(chances)


def recent_scores(history: list[Bracket], min_scores: int) -> dict[str, list[float]]:
    """Collect each gender's most recent completed heat scores, newest round first, until there are `min_scores`."""
    collected: dict[str, list[float]] = {}
    for bracket in history:
        by_round = bracket.completed_scores_by_round()
        for gender, round_name in reversed(list(by_round)):
            scores = collected.setdefault(gender, [])
            if len(scores) < min_scores:
                scores.extend(score for _, score in by_round[gender, round_name])
    return collected


def fit_score_distributions(scores_by_gender: dict[str, list[float]]) -> dict[str, ScoreDistribution]:
    distributions = {}
    for gender, scores in scores_by_gender.items():
        if len(scores) < MIN_SCORES_TO_FIT:
            raise ValueError(f"need at least {MIN_SCORES_TO_FIT} recent heat scores for gender {gender}")
        distributions[gender] = ScoreDistribution(
            mean=float(np.mean(scores)), sd=float(np.std(scores, ddof=1)), sample_size=len(scores)
        )
    return distributions


def score_distributions(
    history: list[Bracket], min_scores: int, prior: dict[str, tuple[float, float]]
) -> dict[str, ScoreDistribution]:
    """Fit each gender's heat scores to recent heats, falling back to the prior when there are too few."""
    recent = recent_scores(history, min_scores)
    distributions = {}
    for gender in recent.keys() | prior.keys():
        scores = recent.get(gender, [])
        if gender in prior and len(scores) < min_scores:
            mean, sd = prior[gender]
            distributions[gender] = ScoreDistribution(mean=mean, sd=sd, sample_size=0)
        else:
            distributions.update(fit_score_distributions({gender: scores}))
    return distributions


def simulate_event(
    heats: list[PendingHeat],
    byes: list[PendingBye],
    surfer_genders: dict[str, str],
    distributions: dict[str, ScoreDistribution],
    *,
    max_heat_score: float,
    sims: int,
    rng: np.random.Generator,
    ratings: dict[str, float] | None = None,
    record_scores: bool = False,
) -> EventSimulation:
    """Play out the pending heats `sims` times, returning the points each surfer still adds."""
    surfers = event_surfers(heats, byes)
    missing = {surfer_genders[s] for s in surfers} - set(distributions)
    if missing:
        raise ValueError(f"no recent heat scores to fit a score distribution for gender {sorted(missing)}")

    index = {surfer: i for i, surfer in enumerate(surfers)}
    shapes = [
        _rated_beta_params(s, distributions[surfer_genders[s]], (ratings or {}).get(s, 0.0), max_heat_score)
        for s in surfers
    ]
    alpha = np.array([a for a, _ in shapes])
    beta = np.array([b for _, b in shapes])

    rows = np.arange(sims)
    points = np.zeros((sims, len(surfers)))
    finish: dict[str, np.ndarray] = {}
    finish_scores: dict[str, np.ndarray] = {}
    heat_max: dict[str, np.ndarray] = {}
    for heat in heats:
        entrants = np.column_stack([_entrants(entrant, finish, index, sims) for entrant in heat.entrants])
        scores = max_heat_score * rng.beta(alpha[entrants], beta[entrants])
        for slot in range(entrants.shape[1]):
            points[rows, entrants[:, slot]] += scores[:, slot]
        order = np.argsort(-scores, axis=1)
        finish[heat.heat_id] = np.take_along_axis(entrants, order, axis=1)
        if record_scores:
            finish_scores[heat.heat_id] = np.take_along_axis(scores, order, axis=1)
        heat_max[heat.heat_id] = scores.max(axis=1)

    for bye in byes:
        credit = np.full(sims, bye.known_max)
        for heat_id in bye.heat_ids:
            credit = np.maximum(credit, heat_max[heat_id])
        for surfer in bye.surfers:
            points[:, index[surfer]] += credit
    return EventSimulation(
        surfers=surfers, points=points, finish=finish, finish_scores=finish_scores if record_scores else None
    )


def project_league(
    base_totals: dict[str, float],
    weights: dict[str, dict[str, int]],
    multiplier: float,
    event: EventSimulation,
) -> LeagueSimulation:
    teams = list(base_totals)
    weight_matrix = np.array([[weights.get(team, {}).get(s, 0) for s in event.surfers] for team in teams], dtype=float)
    totals = np.array([base_totals[team] for team in teams]) + multiplier * event.points @ weight_matrix.T
    return LeagueSimulation(
        teams=teams,
        final_totals=totals,
        places=finishing_places(totals),
        heat_winners={heat_id: event.winners(heat_id) for heat_id in event.finish},
    )


def finishing_places(totals: np.ndarray) -> np.ndarray:
    return 1 + (totals[:, None, :] > totals[:, :, None]).sum(axis=2)


def event_surfers(heats: list[PendingHeat], byes: list[PendingBye]) -> list[str]:
    in_heats = {entrant for heat in heats for entrant in heat.entrants if isinstance(entrant, str)}
    return sorted(in_heats | {surfer for bye in byes for surfer in bye.surfers})


def place_probabilities(sim: LeagueSimulation, places: int) -> dict[str, list[float]]:
    return {
        team: [float(np.mean(sim.places[:, i] == place)) for place in range(1, places + 1)]
        for i, team in enumerate(sim.teams)
    }


def expected_totals(sim: LeagueSimulation) -> dict[str, float]:
    return {team: float(np.mean(sim.final_totals[:, i])) for i, team in enumerate(sim.teams)}


def heat_impacts(sim: LeagueSimulation, team: str, place: int) -> list[HeatImpact]:
    """Rank the simulated heats by how much their winner changes `team`'s chance of finishing `place` or better."""
    reached = sim.places[:, sim.teams.index(team)] <= place
    impacts = []
    for heat_id, winners in sim.heat_winners.items():
        surfers, counts = np.unique(winners, return_counts=True)
        outcomes = [
            WinnerOutcome(
                surfer=str(surfer),
                win_share=float(count / len(winners)),
                target_chance=float(np.mean(reached[winners == surfer])),
            )
            for surfer, count in zip(surfers, counts, strict=True)
        ]
        outcomes.sort(key=lambda outcome: outcome.win_share, reverse=True)
        impacts.append(HeatImpact(heat_id, outcomes))
    return sorted(impacts, key=lambda impact: impact.swing, reverse=True)


def chance_to_beat_average(field: ScoreDistribution, rating: float, max_heat_score: float, *, seed: int = 0) -> float:
    """Estimate how often a surfer with this rating outscores an unrated surfer from the same field."""
    rng = np.random.default_rng(seed)
    rated = rng.beta(*field.shifted(rating).beta_params(max_heat_score), CALIBRATION_DRAWS)
    average = rng.beta(*field.beta_params(max_heat_score), CALIBRATION_DRAWS)
    return float(np.mean(rated > average))


def _rated_beta_params(
    surfer: str, field: ScoreDistribution, rating: float, max_heat_score: float
) -> tuple[float, float]:
    try:
        return field.shifted(rating).beta_params(max_heat_score)
    except ValueError as error:
        raise ValueError(f"rating {rating:+.2f} for {surfer} is out of range: {error}") from error


def _entrants(entrant: str | Feed, finish: dict[str, np.ndarray], index: dict[str, int], sims: int) -> np.ndarray:
    if isinstance(entrant, Feed):
        return finish[entrant.heat_id][:, entrant.place - 1]
    return np.full(sims, index[entrant])
