from pathlib import Path

import numpy as np
import pytest

from wsl_optimization.cli import main
from wsl_optimization.forecast import forecast_season
from wsl_optimization.season import load_season
from wsl_optimization.simulate import ScoreDistribution, expected_totals, place_probabilities

FIELDS = {"M": ScoreDistribution(12.0, 4.0, 10), "W": ScoreDistribution(7.0, 3.0, 10)}


def test_season_forecast_adds_the_future_event_from_its_format(league_dir: Path):
    season = load_season(league_dir)
    current = season.event()

    league, draws = forecast_season(
        season, current, FIELDS, {}, sims=2_000, rng=np.random.default_rng(0), optimise_for=None
    )

    assert [d.event.event_id for d in draws] == ["02-beta"]
    assert draws[0].generated
    current_totals = np.array([season.current_totals(current)[t] for t in league.teams])
    assert (league.final_totals >= current_totals).all()
    assert sum(p[0] for p in place_probabilities(league, 1).values()) == pytest.approx(1.0)


def test_optimising_a_team_in_future_events_raises_its_expected_total(league_dir: Path):
    season = load_season(league_dir)

    def expected_total(optimise_for):
        league, _ = forecast_season(
            season, season.event(), FIELDS, {}, sims=4_000, rng=np.random.default_rng(0), optimise_for=optimise_for
        )
        return expected_totals(league)["c"]

    assert expected_total("c") > expected_total(None)


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["status"], "Heats: 4 of 8 complete."),
        (["best-case", "--team", "c"], "Best case for c"),
        (["simulate", "--sims", "500", "--team", "b"], "b finishes 1st"),
        (["ratings"], "Surfer m3"),
        (["season", "--sims", "500", "--team", "c"], "Beta Pro: draw generated"),
        (
            ["pick", "--event", "alpha", "--team", "c", "--sims", "500", "--place", "1", "--scenarios", "50"],
            "Best chance",
        ),
    ],
)
def test_commands_run_on_a_small_league(league_dir: Path, capsys, args: list[str], expected: str):
    main([*args, "--data", str(league_dir)])

    assert expected in capsys.readouterr().out


def test_new_event_writes_the_draw_and_field(league_dir: Path, capsys):
    main(["new-event", "beta", "--data", str(league_dir)])

    assert (league_dir / "2027/events/02-beta/heats.csv").exists()
    assert "m1,A" in (league_dir / "2027/events/02-beta/field.csv").read_text()


def test_data_errors_exit_with_a_message(league_dir: Path, capsys):
    with pytest.raises(SystemExit):
        main(["status", "--event", "nope", "--data", str(league_dir)])

    assert "data error" in capsys.readouterr().err
