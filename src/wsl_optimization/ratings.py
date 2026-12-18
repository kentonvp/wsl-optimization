from wsl_optimization.bracket import Bracket


def form_ratings(history: list[Bracket], *, prior_heats: float, event_decay: float) -> dict[str, float]:
    """Rate each surfer by their decayed, shrunk average margin over their round's average heat score."""
    margin_sums: dict[str, float] = {}
    weight_sums: dict[str, float] = {}
    for events_ago, bracket in enumerate(history):
        weight = event_decay**events_ago
        for pairs in bracket.completed_scores_by_round().values():
            round_mean = sum(score for _, score in pairs) / len(pairs)
            for surfer, score in pairs:
                margin_sums[surfer] = margin_sums.get(surfer, 0.0) + weight * (score - round_mean)
                weight_sums[surfer] = weight_sums.get(surfer, 0.0) + weight
    return {surfer: margin_sums[surfer] / (weight_sums[surfer] + prior_heats) for surfer in margin_sums}


def combine(form: dict[str, float], adjustments: dict[str, float]) -> dict[str, float]:
    return {surfer: form.get(surfer, 0.0) + adjustments.get(surfer, 0.0) for surfer in form.keys() | adjustments.keys()}
