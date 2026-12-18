from dataclasses import dataclass

import numpy as np

from wsl_optimization.bracket import Bracket
from wsl_optimization.simulate import EventSimulation


@dataclass(frozen=True)
class SurferOutlook:
    expected_points: float
    win_event: float
    heats: dict[str, tuple[float, float]]


def final_heats(bracket: Bracket) -> dict[str, str]:
    """Find each gender's final: the last heat that feeds no other heat."""
    feeders = {slot.feed.heat_id for heat in bracket.heats for slot in heat.slots if slot.feed is not None}
    finals: dict[str, str] = {}
    for heat in bracket.heats:
        if heat.heat_id not in feeders:
            finals[heat.gender] = heat.heat_id
    return finals


def surfer_outlooks(
    bracket: Bracket, sim: EventSimulation, so_far: dict[str, float], genders: dict[str, str]
) -> dict[str, SurferOutlook]:
    """Summarise each surfer's simulated event: expected points, title chance, and chance to surf and win each heat."""
    sims = len(sim.points)
    index_count = len(sim.surfers)
    surf_share: dict[str, np.ndarray] = {}
    win_share: dict[str, np.ndarray] = {}
    for heat_id, finish in sim.finish.items():
        appearances = np.zeros(index_count)
        for slot in range(finish.shape[1]):
            appearances += np.bincount(finish[:, slot], minlength=index_count)
        surf_share[heat_id] = appearances / sims
        win_share[heat_id] = np.bincount(finish[:, 0], minlength=index_count) / sims

    finals = final_heats(bracket)
    decided = {gender: heat_id for gender, heat_id in finals.items() if heat_id in bracket.finish_order}
    champions = {gender: bracket.finish_order[heat_id][0] for gender, heat_id in decided.items()}
    expected = sim.points.mean(axis=0) if sims else np.zeros(index_count)
    index = {surfer: i for i, surfer in enumerate(sim.surfers)}

    outlooks: dict[str, SurferOutlook] = {}
    for surfer in bracket.surfers() | set(sim.surfers):
        i = index.get(surfer)
        heats = {
            heat_id: (float(surf_share[heat_id][i]), float(win_share[heat_id][i]))
            for heat_id in sim.finish
            if i is not None and surf_share[heat_id][i] > 0
        }
        gender = genders[surfer]
        final = finals.get(gender)
        if gender in champions:
            title = 1.0 if champions[gender] == surfer else 0.0
        elif final is not None and final in win_share and i is not None:
            title = float(win_share[final][i])
        else:
            title = 0.0
        outlooks[surfer] = SurferOutlook(
            expected_points=so_far.get(surfer, 0.0) + (float(expected[i]) if i is not None else 0.0),
            win_event=title,
            heats=heats,
        )
    return outlooks
