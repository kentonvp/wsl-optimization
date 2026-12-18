import pytest

from wsl_optimization.bracket import Feed, PendingBye, PendingHeat
from wsl_optimization.scenario import best_scenario

MAX = 20.0


def solve(team, totals, weights, heats, byes=(), *, multiplier=1.0, place=1):
    return best_scenario(
        team, totals, weights, heats, list(byes), multiplier=multiplier, max_heat_score=MAX, place=place
    )


def final(a: str, b: str) -> list[PendingHeat]:
    return [PendingHeat("F", "F", "M", (a, b))]


def test_team_closes_a_gap_smaller_than_one_heat():
    scenario = solve("a", {"a": 90.0, "b": 100.0}, {"a": {"x": 1}, "b": {"y": 1}}, final("x", "y"))

    assert scenario.margin == pytest.approx(10.0)
    assert scenario.results[0].finish == ["x", "y"]
    assert scenario.results[0].scores == {"x": MAX, "y": 0.0}


def test_team_is_eliminated_when_the_gap_exceeds_its_best_case():
    scenario = solve("a", {"a": 70.0, "b": 100.0}, {"a": {"x": 1}, "b": {"y": 1}}, final("x", "y"))

    assert scenario.margin == pytest.approx(-10.0)


def test_power_surfer_and_event_multiplier_scale_the_gain():
    scenario = solve("a", {"a": 50.0, "b": 100.0}, {"a": {"x": 2}, "b": {"y": 1}}, final("x", "y"), multiplier=1.5)

    assert scenario.margin == pytest.approx(10.0)


def test_shared_surfer_at_equal_weight_cancels_out():
    scenario = solve("a", {"a": 90.0, "b": 100.0}, {"a": {"x": 1}, "b": {"x": 1}}, final("x", "y"))

    assert scenario.margin == pytest.approx(-10.0)


def test_surfer_only_scores_in_later_heats_they_win_their_way_into():
    heats = [
        PendingHeat("SF1", "SF", "M", ("x", "p")),
        PendingHeat("SF2", "SF", "M", ("q", "r")),
        PendingHeat("F", "F", "M", (Feed(1, "SF1"), Feed(1, "SF2"))),
    ]

    scenario = solve("a", {"a": 0.0, "b": 45.0}, {"a": {"x": 1}, "b": {"p": 1}}, heats)

    assert scenario.margin == pytest.approx(-5.0)
    assert "x" in scenario.results[-1].finish


def test_three_surfer_heat_sends_its_top_two_on():
    heats = [PendingHeat("H1", "R1", "M", ("x", "y", "z")), PendingHeat("F", "F", "M", (Feed(1, "H1"), Feed(2, "H1")))]

    scenario = solve("a", {"a": 0.0, "b": 100.0}, {"a": {"z": 1}, "b": {"x": 1, "y": 1}}, heats)

    assert scenario.margin == pytest.approx(-100.0 + 40.0)
    assert "z" in scenario.results[1].finish


def test_bye_surfer_collects_the_top_score_of_the_round_they_skip():
    heats = [PendingHeat("R1", "R1", "M", ("x", "y")), PendingHeat("R2", "R2", "M", ("c", Feed(1, "R1")))]
    byes = [PendingBye("M", "R1", ("c",), known_max=5.0, heat_ids=("R1",))]

    scenario = solve("a", {"a": 0.0, "b": 100.0}, {"a": {"c": 1}, "b": {"x": 1}}, heats, byes)

    assert scenario.margin == pytest.approx(-100.0 + 40.0)


def test_lower_place_only_requires_beating_enough_rivals():
    totals = {"a": 80.0, "b": 110.0, "c": 85.0}
    weights = {"a": {"x": 1}, "b": {}, "c": {}}

    assert solve("a", totals, weights, final("x", "y"), place=1).margin == pytest.approx(-10.0)
    assert solve("a", totals, weights, final("x", "y"), place=2).margin == pytest.approx(15.0)


def test_place_outside_the_league_is_rejected():
    with pytest.raises(ValueError, match="place"):
        solve("a", {"a": 0.0, "b": 0.0}, {}, final("x", "y"), place=2)
