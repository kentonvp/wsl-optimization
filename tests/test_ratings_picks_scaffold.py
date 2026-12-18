from pathlib import Path

import numpy as np
import pytest

from wsl_optimization.bracket import parse_heats
from wsl_optimization.errors import DataError
from wsl_optimization.picks import Lineup, best_chance_lineup, best_expected_lineup, lineup_points
from wsl_optimization.ratings import combine, form_ratings
from wsl_optimization.scaffold import seeded_draw, tiers_by_seed, write_event_files
from wsl_optimization.season import load_season

GENDERS = {s: "M" for s in ("a", "b", "p", "q")} | {"w1": "W", "w2": "W"}


def completed(*scores: tuple[str, float]):
    rows = [{"heat_id": "H1", "round": "R1", "surfer_id": s, "source": "", "score": str(v)} for s, v in scores]
    return parse_heats(rows, GENDERS)


def test_form_rating_is_the_shrunk_margin_over_the_round_average():
    ratings = form_ratings([completed(("a", 14.0), ("b", 10.0))], prior_heats=3, event_decay=0.8)

    assert ratings == {"a": pytest.approx(2.0 / 4), "b": pytest.approx(-2.0 / 4)}


def test_older_events_count_for_less():
    newer, older = completed(("a", 12.5), ("b", 11.5)), completed(("a", 16.0), ("b", 8.0))

    ratings = form_ratings([newer, older], prior_heats=0, event_decay=0.5)

    assert ratings["a"] == pytest.approx((0.5 + 0.5 * 4.0) / 1.5)


def test_adjustments_add_to_form():
    assert combine({"a": 1.0}, {"a": 0.5, "b": -1.0}) == {"a": 1.5, "b": -1.0}


def test_expected_lineup_takes_the_best_of_each_tier_and_powers_the_best_surfer():
    expected = {"a": 30.0, "b": 10.0, "p": 25.0, "q": 5.0, "w1": 8.0, "w2": 9.0}
    tiers = {"a": "A", "b": "A", "p": "B", "q": "B", "w1": "A", "w2": "B"}

    lineup = best_expected_lineup(expected, tiers, GENDERS, per_tier=1)

    assert lineup == Lineup(surfers={"M": ["a", "p"], "W": ["w1", "w2"]}, power={"M": "a", "W": "w2"})


def test_expected_lineup_needs_enough_surfers_per_tier():
    with pytest.raises(ValueError, match="tier A"):
        best_expected_lineup({"a": 1.0}, {"a": "A"}, GENDERS, per_tier=2)


def test_chance_lineup_prefers_a_steady_surfer_when_steady_is_enough():
    surfers = ["p", "q"]
    points = np.array([[10.0, 0.0], [10.0, 30.0]] * 50)
    rival = np.full((100, 1), 108.0)

    chance = best_chance_lineup(
        points,
        surfers,
        {"p": "A", "q": "A"},
        GENDERS,
        rival,
        my_base=100.0,
        multiplier=1.0,
        per_tier=1,
        power_weight=1,
        place=1,
        time_limit=10.0,
    )

    assert chance.lineup.surfers == {"M": ["p"]}
    assert chance.in_sample_chance == pytest.approx(1.0)
    assert lineup_points(points, surfers, chance.lineup, 1)[:2].tolist() == [10.0, 10.0]


def test_seeded_draw_fills_the_template_in_ranking_order(league_dir: Path):
    season = load_season(league_dir)

    rows, tiers = seeded_draw(season, season.event("beta"))

    assert [r["surfer_id"] for r in rows[:2]] == ["m3", "m6"]
    assert tiers["m1"] == "A" and tiers["m3"] == "B" and tiers["m6"] == "C" and tiers["w4"] == "C"


def test_tiers_follow_the_configured_sizes():
    assert tiers_by_seed({"M": ["a", "b", "p"]}, {"M": [1, 1, 1]}) == {"a": "A", "b": "B", "p": "C"}


def test_new_event_files_never_overwrite(tmp_path: Path):
    write_event_files(tmp_path, [], {})

    with pytest.raises(DataError, match="refusing to overwrite"):
        write_event_files(tmp_path, [], {})


def test_new_event_files_use_plain_newlines(tmp_path: Path):
    row = {"heat_id": "F", "round": "F", "surfer_id": "a", "source": "", "score": ""}

    paths = write_event_files(tmp_path, [row], {"a": "A"})

    assert all(b"\r" not in path.read_bytes() for path in paths)
