import json
import shutil
from pathlib import Path

import pytest

from wsl_optimization.errors import DataError
from wsl_optimization.season import app_rounded, bracket_history, load_season

REPO_DATA = Path(__file__).parent.parent / "data"


def test_repo_data_matches_the_event_points_shown_in_the_app():
    season = load_season(REPO_DATA, "2026")
    event = season.event("pipe-masters")

    assert event.team_points_so_far() == event.app_event_points


def test_app_rounds_half_up_to_the_cent():
    assert app_rounded(428.13 * 1.5) == 642.20
    assert app_rounded(358.05 * 1.5) == 537.08


def test_event_points_count_completed_heats_byes_and_power_surfers(league_dir: Path):
    season = load_season(league_dir)
    event = season.event()

    assert event.points_so_far()["m1"] == 14.0
    assert event.team_points_so_far() == {"a": 82.0, "b": 72.0, "c": 72.0}
    assert season.current_totals(event) == {"a": 182.0, "b": 162.0, "c": 152.0}


def test_standings_carry_forward_from_completed_events(league_dir: Path):
    alpha = league_dir / "2027/events/01-alpha/heats.csv"
    alpha.write_text(
        alpha.read_text()
        .replace("M-SF1,SF,m1,,\n", "M-SF1,SF,m1,,10.00\n")
        .replace("M-SF1,SF,m3,1st:M-R1-H1,\n", "M-SF1,SF,m3,1st:M-R1-H1,11.00\n")
        .replace("M-SF2,SF,m2,,\n", "M-SF2,SF,m2,,13.00\n")
        .replace("M-SF2,SF,m5,1st:M-R1-H2,\n", "M-SF2,SF,m5,1st:M-R1-H2,4.00\n")
        .replace("M-F,F,,1st:M-SF1,\n", "M-F,F,m3,1st:M-SF1,15.00\n")
        .replace("M-F,F,,1st:M-SF2,\n", "M-F,F,m2,1st:M-SF2,12.00\n")
        .replace("W-F,F,w1,1st:W-SF1,\n", "W-F,F,w1,1st:W-SF1,9.00\n")
        .replace("W-F,F,w3,1st:W-SF2,\n", "W-F,F,w3,1st:W-SF2,3.00\n")
    )
    (league_dir / "2027/events/02-beta").mkdir()
    (league_dir / "2027/events/02-beta/heats.csv").write_text(
        "heat_id,round,surfer_id,source,score\nW-F,F,w1,,\nW-F,F,w2,,\n"
    )
    season = load_season(league_dir)

    totals = season.standings_before_event(season.event("beta"))

    assert totals == {
        "a": 100 + 82 + 2 * 10 + 11 + 15 + 4 + 2 * 9 + 3,
        "b": 90 + 72 + 2 * (13 + 12) + 2 * 3,
        "c": 80 + 72 + 2 * 10 + 4 + 9,
    }


def test_team_missing_from_picks_scores_nothing(league_dir: Path):
    picks_path = league_dir / "2027/events/01-alpha/picks.json"
    picks = json.loads(picks_path.read_text())
    del picks["c"]
    picks_path.write_text(json.dumps(picks))

    assert load_season(league_dir).event().team_points_so_far()["c"] == 0.0


def test_power_surfer_must_be_on_the_team(league_dir: Path):
    picks_path = league_dir / "2027/events/01-alpha/picks.json"
    picks = json.loads(picks_path.read_text())
    picks["a"]["men"]["power"] = "m6"
    picks_path.write_text(json.dumps(picks))

    with pytest.raises(DataError, match="power surfer m6"):
        load_season(league_dir)


def test_events_are_found_by_part_of_their_id(league_dir: Path):
    season = load_season(league_dir)

    assert season.event("beta").event_id == "02-beta"
    with pytest.raises(DataError, match="matches 2 events"):
        season.event("-")


def test_history_reaches_back_into_earlier_seasons(league_dir: Path):
    shutil.copytree(league_dir / "2027", league_dir / "2026")
    (league_dir / "2026/season.toml").write_text((league_dir / "2026/season.toml").read_text().replace("2027", "2026"))
    season = load_season(league_dir)

    history = bracket_history(league_dir, season, season.event())

    assert len(history) == 2


def test_event_wave_must_be_a_known_kind(league_dir: Path):
    toml = league_dir / "2027/season.toml"
    toml.write_text(toml.read_text().replace('name = "Alpha Pro"\n', 'name = "Alpha Pro"\nwave = "sideways"\n'))

    with pytest.raises(DataError, match="wave 'sideways'"):
        load_season(league_dir)
