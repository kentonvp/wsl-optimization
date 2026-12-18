from dataclasses import dataclass

import highspy

from wsl_optimization.bracket import Feed, PendingBye, PendingHeat

type Presence = tuple[int, list[highspy.highs_var]]


@dataclass(frozen=True)
class HeatResult:
    heat_id: str
    finish: list[str]
    scores: dict[str, float]


@dataclass(frozen=True)
class Scenario:
    margin: float
    results: list[HeatResult]
    totals: dict[str, float]


def best_scenario(
    team: str,
    base_totals: dict[str, float],
    weights: dict[str, dict[str, int]],
    heats: list[PendingHeat],
    byes: list[PendingBye],
    *,
    multiplier: float,
    max_heat_score: float,
    place: int = 1,
) -> Scenario:
    """Find the heat outcome that maximises `team`'s smallest lead over the rivals it must beat to reach `place`."""
    rivals = [rival for rival in base_totals if rival != team]
    if not 1 <= place <= len(rivals):
        raise ValueError(f"place must be between 1 and {len(rivals)}")

    h = highspy.Highs()
    h.silent()
    candidates = _candidates(heats)
    positions = {
        (heat.heat_id, s, p): h.addBinary()
        for heat in heats
        for s in candidates[heat.heat_id]
        for p in range(1, len(heat.entrants) + 1)
    }
    scores = {
        (heat.heat_id, s): h.addVariable(lb=0, ub=max_heat_score) for heat in heats for s in candidates[heat.heat_id]
    }
    presence = {
        (heat.heat_id, s): _presence(heat, s, candidates, positions) for heat in heats for s in candidates[heat.heat_id]
    }

    for heat in heats:
        surfers, places = candidates[heat.heat_id], range(1, len(heat.entrants) + 1)
        for p in places:
            h.addConstr(sum(positions[heat.heat_id, s, p] for s in surfers) == 1)
        for s in surfers:
            present = _expression(presence[heat.heat_id, s])
            h.addConstr(sum(positions[heat.heat_id, s, p] for p in places) == present)
            h.addConstr(scores[heat.heat_id, s] <= max_heat_score * present)
        for s in surfers:
            for t in surfers:
                if s == t:
                    continue
                for p in places:
                    for q in places:
                        if p < q:
                            h.addConstr(
                                scores[heat.heat_id, s]
                                >= scores[heat.heat_id, t]
                                - max_heat_score * (2 - positions[heat.heat_id, s, p] - positions[heat.heat_id, t, q])
                            )

    credits = {}
    for bye in byes:
        credit = h.addVariable(lb=bye.known_max, ub=max_heat_score)
        options = [(bye.known_max, h.addBinary())]
        for heat_id in bye.heat_ids:
            for s in candidates[heat_id]:
                h.addConstr(credit >= scores[heat_id, s])
                options.append((scores[heat_id, s], h.addBinary()))
        for value, chosen in options:
            h.addConstr(credit <= value + max_heat_score * (1 - chosen))
        h.addConstr(sum(chosen for _, chosen in options) == 1)
        credits[bye.gender, bye.round] = credit

    def weight_diff(rival: str, surfer: str) -> int:
        return weights.get(team, {}).get(surfer, 0) - weights.get(rival, {}).get(surfer, 0)

    scored_terms = [(s, scores[key]) for key in scores for s in [key[1]]]
    scored_terms += [(s, credits[bye.gender, bye.round]) for bye in byes for s in bye.surfers]
    bound = max(
        abs(base_totals[team] - base_totals[rival])
        + multiplier * max_heat_score * sum(abs(weight_diff(rival, s)) for s, _ in scored_terms)
        for rival in rivals
    )
    margin = h.addVariable(lb=-bound, ub=bound)
    finishes_ahead_of = {rival: h.addBinary() for rival in rivals}
    for rival in rivals:
        lead = base_totals[team] - base_totals[rival]
        for surfer, term in scored_terms:
            if diff := weight_diff(rival, surfer):
                lead = lead + multiplier * diff * term
        h.addConstr(margin <= lead + 2 * bound * (1 - finishes_ahead_of[rival]))
    h.addConstr(sum(finishes_ahead_of.values()) >= len(rivals) - (place - 1))

    h.maximize(margin)
    if h.getModelStatus() != highspy.HighsModelStatus.kOptimal:
        raise RuntimeError(f"solver did not find an optimal scenario: {h.getModelStatus()}")

    results = []
    for heat in heats:
        surfers = candidates[heat.heat_id]
        finish = [
            next(s for s in surfers if h.val(positions[heat.heat_id, s, p]) > 0.5)
            for p in range(1, len(heat.entrants) + 1)
        ]
        results.append(HeatResult(heat.heat_id, finish, {s: round(h.val(scores[heat.heat_id, s]), 2) for s in finish}))
    surfer_points: dict[str, float] = {}
    for result in results:
        for surfer, score in result.scores.items():
            surfer_points[surfer] = surfer_points.get(surfer, 0.0) + score
    for bye in byes:
        for surfer in bye.surfers:
            surfer_points[surfer] = surfer_points.get(surfer, 0.0) + h.val(credits[bye.gender, bye.round])
    totals = {
        t: total + multiplier * sum(w * surfer_points.get(s, 0.0) for s, w in weights.get(t, {}).items())
        for t, total in base_totals.items()
    }
    return Scenario(margin=h.val(margin), results=results, totals=totals)


def _candidates(heats: list[PendingHeat]) -> dict[str, list[str]]:
    candidates: dict[str, list[str]] = {}
    for heat in heats:
        surfers: list[str] = []
        for entrant in heat.entrants:
            for surfer in candidates[entrant.heat_id] if isinstance(entrant, Feed) else [entrant]:
                if surfer not in surfers:
                    surfers.append(surfer)
        candidates[heat.heat_id] = surfers
    return candidates


def _presence(
    heat: PendingHeat,
    surfer: str,
    candidates: dict[str, list[str]],
    positions: dict[tuple[str, str, int], highspy.highs_var],
) -> Presence:
    """Express whether `surfer` surfs `heat` as a constant plus the feeder-place binaries that put them there."""
    constant, variables = 0, []
    for entrant in heat.entrants:
        if isinstance(entrant, Feed):
            if surfer in candidates[entrant.heat_id]:
                variables.append(positions[entrant.heat_id, surfer, entrant.place])
        elif entrant == surfer:
            constant += 1
    return constant, variables


def _expression(presence: Presence):
    constant, variables = presence
    return constant + sum(variables) if variables else constant
