import numpy as np
import pytest

from wsl_optimization.bracket import Feed, PendingBye, PendingHeat
from wsl_optimization.simulate import (
    ScoreDistribution,
    chance_to_beat_average,
    fit_score_distributions,
    heat_impacts,
    place_probabilities,
    project_league,
    score_distributions,
    simulate_event,
)

MAX = 20.0
EVEN_FIELD = {"M": ScoreDistribution(mean=12.0, sd=4.0, sample_size=10)}
GENDERS = {s: "M" for s in "abcdpqrxyz"}


def run(heats, byes=(), *, sims=20_000, distributions=EVEN_FIELD, ratings=None):
    return simulate_event(
        list(heats),
        list(byes),
        GENDERS,
        distributions,
        max_heat_score=MAX,
        sims=sims,
        rng=np.random.default_rng(1),
        ratings=ratings,
    )


def final(a: str, b: str) -> list[PendingHeat]:
    return [PendingHeat("F", "F", "M", (a, b))]


def test_beta_params_reproduce_the_fitted_mean_and_sd():
    alpha, beta = ScoreDistribution(mean=12.0, sd=4.0, sample_size=10).beta_params(MAX)
    total = alpha + beta

    assert MAX * alpha / total == pytest.approx(12.0)
    assert MAX * np.sqrt(alpha * beta / (total**2 * (total + 1))) == pytest.approx(4.0)


def test_beta_params_reject_a_spread_too_wide_for_the_score_range():
    with pytest.raises(ValueError, match="no beta distribution"):
        ScoreDistribution(mean=10.0, sd=11.0, sample_size=10).beta_params(MAX)


def test_fit_needs_at_least_two_scores_per_gender():
    with pytest.raises(ValueError, match="at least 2"):
        fit_score_distributions({"W": [7.5]})


def test_evenly_matched_heat_splits_the_league_roughly_in_half():
    league = project_league({"a": 50.0, "b": 50.0}, {"a": {"x": 1}, "b": {"y": 1}}, 1.0, run(final("x", "y")))

    assert place_probabilities(league, 1)["a"][0] == pytest.approx(0.5, abs=0.02)


def test_team_out_of_reach_never_overtakes_the_leader():
    weights = {"a": {}, "b": {"x": 2, "y": 2}}
    league = project_league({"a": 100.0, "b": 0.0}, weights, 1.0, run(final("x", "y")))

    assert place_probabilities(league, 2)["a"] == [1.0, 0.0]


def test_surfer_knocked_out_of_a_feeder_heat_never_wins_a_later_one():
    heats = [
        PendingHeat("SF1", "SF", "M", ("x", "p")),
        PendingHeat("SF2", "SF", "M", ("q", "r")),
        PendingHeat("F", "F", "M", (Feed(1, "SF1"), Feed(1, "SF2"))),
    ]

    sim = run(heats)

    x_won_semi = sim.winners("SF1") == "x"
    assert set(sim.winners("F")[x_won_semi]) <= {"x", "q", "r"}
    assert set(sim.winners("F")[~x_won_semi]) <= {"p", "q", "r"}


def test_bye_credit_is_the_top_score_of_the_skipped_round():
    steady = {"M": ScoreDistribution(mean=10.0, sd=0.01, sample_size=10)}
    heats = [PendingHeat("R1", "R1", "M", ("x", "y")), PendingHeat("R2", "R2", "M", ("c", Feed(1, "R1")))]
    byes = [PendingBye("M", "R1", ("c",), known_max=9.0, heat_ids=("R1",))]

    sim = run(heats, byes, sims=200, distributions=steady, ratings={"x": 5.0, "y": -5.0})

    c_points = sim.points[:, sim.surfers.index("c")]
    assert c_points == pytest.approx(np.full(200, 15.0 + 10.0), abs=0.2)


def test_rated_surfer_wins_more_often_than_an_average_one():
    sim = run(final("x", "y"), ratings={"x": 3.0})

    assert np.mean(sim.winners("F") == "x") > 0.65


def test_rating_that_pushes_the_mean_past_the_score_range_names_the_surfer():
    with pytest.raises(ValueError, match="rating \\+9.00 for x"):
        run(final("x", "y"), sims=10, ratings={"x": 9.0})


def test_heat_impacts_show_a_team_needs_its_own_surfer_to_win():
    league = project_league({"a": 95.0, "b": 100.0}, {"a": {"x": 1}, "b": {}}, 1.0, run(final("x", "y")))

    [impact] = heat_impacts(league, "a", place=1)

    chance_by_winner = {outcome.surfer: outcome.target_chance for outcome in impact.outcomes}
    assert chance_by_winner["x"] > chance_by_winner["y"]


def test_chance_to_beat_average_is_even_for_an_unrated_surfer_and_rises_with_rating():
    field = EVEN_FIELD["M"]

    assert chance_to_beat_average(field, 0.0, MAX) == pytest.approx(0.5, abs=0.01)
    assert chance_to_beat_average(field, 2.0, MAX) > chance_to_beat_average(field, 1.0, MAX) > 0.5


def test_prior_stands_in_when_there_are_too_few_recent_scores():
    distributions = score_distributions([], min_scores=12, prior={"M": (11.0, 3.5)})

    assert distributions == {"M": ScoreDistribution(mean=11.0, sd=3.5, sample_size=0)}
