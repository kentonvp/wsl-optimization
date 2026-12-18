from pathlib import Path

import pytest

from wsl_optimization.backtest import pre_lock_view
from wsl_optimization.cli import main
from wsl_optimization.errors import DataError
from wsl_optimization.season import load_season


def test_pre_lock_view_hides_results_picks_and_later_events(league_dir: Path):
    season = load_season(league_dir)

    pre_season, pre_event = pre_lock_view(season, season.event("alpha"))

    assert [e.event_id for e in pre_season.events] == ["01-alpha"]
    assert pre_event.picks is None
    assert pre_event.points_so_far() == {}
    assert pre_event.tiers == season.event("alpha").tiers


def test_pre_lock_view_refuses_an_event_that_starts_mid_draw(league_dir: Path):
    (league_dir / "2027/events/01-alpha/earlier_round_scores.csv").write_text("surfer_id,round,score\nm1,R0,5.0\n")
    season = load_season(league_dir)

    with pytest.raises(DataError, match="doesn't start at round 1"):
        pre_lock_view(season, season.event("alpha"))


def test_backtest_command_judges_lineups_in_hindsight(league_dir: Path, capsys):
    args = ["--event", "alpha", "--team", "c", "--sims", "500", "--scenarios", "30", "--time-limit", "5"]

    main(["backtest", *args, "--data", str(league_dir)])

    out = capsys.readouterr().out
    assert "using only what was known when teams locked" in out
    assert "c's real picks" in out
