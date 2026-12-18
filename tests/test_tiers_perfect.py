from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wsl_optimization.cli import main
from wsl_optimization.errors import DataError
from wsl_optimization.perfect import POWER, perfect_team, shortfalls
from wsl_optimization.season import Season, load_season
from wsl_optimization.tiers import SeedBand, draw_agrees, event_tiers, ranking_before
from wsl_optimization.web.app import create_app

BETA_DRAW = """\
heat_id,round,surfer_id,source,score
M-R1-H1,R1,m3,,
M-R1-H1,R1,m6,,
M-R1-H2,R1,m4,,
M-R1-H2,R1,m5,,
M-SF1,SF,m1,,
M-SF1,SF,,1st:M-R1-H1,
M-SF2,SF,m2,,
M-SF2,SF,,1st:M-R1-H2,
M-F,F,,1st:M-SF1,
M-F,F,,1st:M-SF2,
W-SF1,SF,w1,,
W-SF1,SF,w4,,
W-SF2,SF,w2,,
W-SF2,SF,w3,,
W-F,F,,1st:W-SF1,
W-F,F,,1st:W-SF2,
"""


def drawn_beta(league_dir: Path, points: dict[str, float], rankings_toml: str = "") -> Season:
    season_dir = league_dir / "2027"
    rows = "".join(f"{surfer},01-alpha,{value}\n" for surfer, value in points.items())
    (season_dir / "ranking_points.csv").write_text("surfer_id,event_id,points\n" + rows)
    (season_dir / "events/02-beta").mkdir(parents=True)
    (season_dir / "events/02-beta/heats.csv").write_text(BETA_DRAW)
    if rankings_toml:
        toml = season_dir / "season.toml"
        toml.write_text(toml.read_text() + "\n[rankings]\n" + rankings_toml)
    return load_season(league_dir)


RANKED: dict[str, float] = {"m1": 10, "m2": 8, "m3": 6, "m4": 5, "m5": 3, "m6": 1, "w1": 4, "w2": 3, "w3": 2, "w4": 1}


def test_tiers_follow_the_ranking_before_the_event(league_dir: Path):
    season = drawn_beta(league_dir, RANKED)

    known = event_tiers(season, season.event("beta"))

    assert known.source == "rankings"
    assert known.tiers == {
        "m1": "A", "m2": "A", "m3": "B", "m4": "B", "m5": "C", "m6": "C",
        "w1": "A", "w2": "B", "w3": "C", "w4": "C",
    }  # fmt: skip
    assert not known.guessed


def test_the_draw_breaks_a_tie_at_a_tier_boundary(league_dir: Path):
    season = drawn_beta(league_dir, RANKED | {"m3": 8})

    known = event_tiers(season, season.event("beta"))

    assert (known.tiers["m2"], known.tiers["m3"]) == ("A", "B")
    assert not known.guessed


def test_a_tie_the_draw_cannot_break_is_a_guess(league_dir: Path):
    season = drawn_beta(league_dir, RANKED | {"w1": 5, "w2": 5, "w3": 1, "w4": 1})

    known = event_tiers(season, season.event("beta"))

    assert known.guessed == {"w1", "w2"}
    assert {known.tiers["w1"], known.tiers["w2"]} == {"A", "B"}


def test_draws_that_contradict_the_ranking_are_not_trusted():
    bands = {"top": SeedBand(1, 0, 0), "low": SeedBand(0, 1, 1)}

    assert draw_agrees(bands, {"top": 5, "low": 3})
    assert not draw_agrees(bands, {"top": 3, "low": 5})


def test_wildcards_and_replacements_go_to_the_last_tier(league_dir: Path):
    points = {s: p for s, p in RANKED.items() if s != "m6"} | {"m5": 5.5}
    season = drawn_beta(league_dir, points, 'replacements = ["m5"]\n')

    known = event_tiers(season, season.event("beta"))

    assert (known.tiers["m5"], known.tiers["m6"]) == ("C", "C")


def test_field_csv_overrides_the_rankings(league_dir: Path):
    season = drawn_beta(league_dir, RANKED)

    known = event_tiers(season, season.event("alpha"))

    assert known.source == "field.csv"
    assert known.tiers["m3"] == "B"


def test_ranking_counts_only_each_surfers_best_results(league_dir: Path):
    season_dir = league_dir / "2027"
    toml = season_dir / "season.toml"
    toml.write_text(toml.read_text() + '\n[[events]]\nid = "03-gamma"\n\n[rankings]\ncounted_results = 1\n')
    (season_dir / "ranking_points.csv").write_text(
        "surfer_id,event_id,points\nm1,01-alpha,3\nm1,02-beta,7\nm1,03-gamma,100\nm2,01-alpha,5\n"
    )
    season = load_season(league_dir)

    assert ranking_before(season, season.event("gamma")) == {"m1": 7, "m2": 5}


def test_perfect_team_takes_the_top_scorers_in_each_tier(league_dir: Path):
    season = load_season(league_dir)
    event = season.event("alpha")

    perfect = perfect_team(season, event)

    assert perfect.total == 83.0
    assert set(perfect.lineup.surfers["W"]) == {"w1", "w2", "w3"}
    assert perfect.lineup.power["W"] == "w3"
    assert perfect.team_totals["a"] == 82.0
    assert event.picks is not None
    lost = [(r.gender, r.tier, r.points_lost) for r in shortfalls(season, perfect, event.picks["a"]) if r.points_lost]
    assert lost == [("W", POWER, 1.0)]


def test_perfect_team_needs_a_draw(league_dir: Path):
    season = load_season(league_dir)

    with pytest.raises(DataError, match="no heats.csv"):
        perfect_team(season, season.event("beta"))


def test_perfect_team_command(league_dir: Path, capsys):
    main(["perfect-team", "--event", "alpha", "--team", "a", "--data", str(league_dir)])

    out = capsys.readouterr().out
    assert "Perfect team: 83.00 event points" in out
    assert "a scored 82.00, 1.00 short of perfect" in out


def test_perfect_team_api(league_dir: Path):
    client = TestClient(create_app(league_dir))

    data = client.get("/api/perfect-team", params={"event": "alpha", "team": "a"}).json()

    assert data["total"] == 83.0
    assert data["mine"]["points"] == 82.0
    assert [t["tier"] for t in data["genders"]["M"]] == ["A", "B", "C"]
    assert [row["team"] for row in data["teams"]] == ["a", "b", "c"]
