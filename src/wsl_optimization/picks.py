from dataclasses import dataclass

import highspy
import numpy as np

from wsl_optimization.season import GENDER_BY_SIDE


@dataclass(frozen=True)
class Lineup:
    surfers: dict[str, list[str]]
    power: dict[str, str]

    def weights(self, power_weight: int) -> dict[str, int]:
        return {
            surfer: power_weight if surfer == self.power[gender] else 1
            for gender, surfers in self.surfers.items()
            for surfer in surfers
        }


@dataclass(frozen=True)
class ChanceLineup:
    lineup: Lineup
    in_sample_chance: float
    proven_optimal: bool


def best_expected_lineup(
    expected: dict[str, float],
    tiers: dict[str, str],
    genders: dict[str, str],
    *,
    per_tier: int,
) -> Lineup:
    surfers: dict[str, list[str]] = {}
    for gender in GENDER_BY_SIDE.values():
        chosen: list[str] = []
        for tier in sorted({t for s, t in tiers.items() if genders[s] == gender}):
            pool = [s for s, t in tiers.items() if t == tier and genders[s] == gender]
            if len(pool) < per_tier:
                raise ValueError(f"tier {tier} ({gender}) has {len(pool)} surfers; need {per_tier}")
            chosen += sorted(pool, key=lambda s: expected.get(s, 0.0), reverse=True)[:per_tier]
        if chosen:
            surfers[gender] = chosen
    power = {gender: max(chosen, key=lambda s: expected.get(s, 0.0)) for gender, chosen in surfers.items()}
    return Lineup(surfers, power)


def best_chance_lineup(
    points: np.ndarray,
    surfers: list[str],
    tiers: dict[str, str],
    genders: dict[str, str],
    rival_totals: np.ndarray,
    *,
    my_base: float,
    multiplier: float,
    per_tier: int,
    power_weight: int,
    place: int,
    time_limit: float,
) -> ChanceLineup:
    """Choose the lineup that reaches `place` or better in the most simulated scenarios."""
    scenarios, rivals = rival_totals.shape
    if not 1 <= place <= rivals:
        raise ValueError(f"place must be between 1 and {rivals}")
    index = {surfer: i for i, surfer in enumerate(surfers)}
    eligible = [s for s in tiers if s in index]

    h = highspy.Highs()
    h.silent()
    h.setOptionValue("time_limit", time_limit)
    picked = {s: h.addBinary() for s in eligible}
    powered = {s: h.addBinary() for s in eligible}
    for s in eligible:
        h.addConstr(powered[s] <= picked[s])
    for gender in GENDER_BY_SIDE.values():
        in_gender = [s for s in eligible if genders[s] == gender]
        if not in_gender:
            continue
        h.addConstr(sum(powered[s] for s in in_gender) == 1)
        for tier in {tiers[s] for s in in_gender}:
            h.addConstr(sum(picked[s] for s in in_gender if tiers[s] == tier) == per_tier)

    columns = [index[s] for s in eligible]
    best_case = my_base + multiplier * power_weight * points[:, columns].sum(axis=1)
    must_beat = rivals - (place - 1)
    certain = 0
    successes = []
    for k in range(scenarios):
        beatable = [r for r in range(rivals) if my_base <= rival_totals[k, r] < best_case[k]]
        already_beaten = int(np.sum(rival_totals[k] < my_base))
        if already_beaten >= must_beat:
            certain += 1
            continue
        if already_beaten + len(beatable) < must_beat:
            continue
        success = h.addBinary()
        successes.append(success)
        my_total = my_base + multiplier * sum(
            points[k, index[s]] * (picked[s] + (power_weight - 1) * powered[s]) for s in eligible
        )
        big_m = best_case[k] - my_base + 1.0
        beats = []
        for r in beatable:
            beat = h.addBinary()
            h.addConstr(my_total >= rival_totals[k, r] + 1e-6 - big_m * (1 - beat))
            beats.append(beat)
        h.addConstr(sum(beats) >= (must_beat - already_beaten) * success)

    mean_points = points.mean(axis=0)
    lineup_mean = sum(mean_points[index[s]] * (picked[s] + (power_weight - 1) * powered[s]) for s in eligible)
    tie_break_scale = 1.0 / (power_weight * mean_points[columns].sum() + 1.0)
    h.maximize(sum(successes) + tie_break_scale * lineup_mean)
    status = h.getModelStatus()
    if status not in (highspy.HighsModelStatus.kOptimal, highspy.HighsModelStatus.kTimeLimit):
        raise RuntimeError(f"solver failed: {status}")

    chosen = [s for s in eligible if h.val(picked[s]) > 0.5]
    lineup = Lineup(
        surfers={
            g: [s for s in chosen if genders[s] == g]
            for g in GENDER_BY_SIDE.values()
            if any(genders[s] == g for s in chosen)
        },
        power={genders[s]: s for s in eligible if h.val(powered[s]) > 0.5},
    )
    return ChanceLineup(
        lineup=lineup,
        in_sample_chance=float((certain + sum(h.val(s) for s in successes)) / scenarios),
        proven_optimal=status == highspy.HighsModelStatus.kOptimal,
    )


def lineup_points(points: np.ndarray, surfers: list[str], lineup: Lineup, power_weight: int) -> np.ndarray:
    index = {surfer: i for i, surfer in enumerate(surfers)}
    weights = lineup.weights(power_weight)
    vector = np.zeros(len(surfers))
    for surfer, weight in weights.items():
        if surfer in index:
            vector[index[surfer]] = weight
    return points @ vector
