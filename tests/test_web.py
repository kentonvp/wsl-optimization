import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from wsl_optimization.bracket import Feed, PendingHeat, parse_heats
from wsl_optimization.insights import final_heats, surfer_outlooks
from wsl_optimization.simulate import ScoreDistribution, simulate_event
from wsl_optimization.web.app import create_app

FULL_LINEUP = {"M": ["m1", "m3", "m5"], "W": ["w1", "w2", "w3"]}
POWER = {"M": "m1", "W": "w1"}


@pytest.fixture
def client(league_dir: Path) -> TestClient:
    return TestClient(create_app(league_dir))


def events(response) -> list[dict]:
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def test_meta_lists_events_and_teams(client: TestClient):
    meta = client.get("/api/meta").json()

    assert [e["id"] for e in meta["events"]] == ["01-alpha", "02-beta"]
    assert meta["teams"] == ["a", "b", "c"]
    assert meta["default_event"] == "01-alpha"


def test_status_orders_teams_by_total(client: TestClient):
    status = client.get("/api/status").json()

    assert [row["team"] for row in status["standings"]] == ["a", "b", "c"]
    assert (status["heats_complete"], status["heats_total"]) == (4, 8)


def test_pre_lock_bracket_shows_no_results_and_coherent_chances(client: TestClient):
    data = client.get("/api/bracket", params={"prelock": True, "sims": 4000}).json()

    assert not any(heat["complete"] for g in data["genders"].values() for heat in g["heats"])
    men = {s: v for s, v in data["surfers"].items() if v["gender"] == "M"}
    assert sum(v["win_event"] for v in men.values()) == pytest.approx(1.0)
    assert men["m1"]["byes"] == ["R1"] and men["m1"]["entry_round"] == "SF"


def test_lineup_evaluation_flags_gaps_and_scores_full_lineups(client: TestClient):
    partial = client.post(
        "/api/lineup/evaluate", json={"team": "c", "prelock": True, "lineup": {"M": ["m1"]}, "power": {"M": "m1"}}
    ).json()
    full = client.post(
        "/api/lineup/evaluate", json={"team": "c", "prelock": True, "lineup": FULL_LINEUP, "power": POWER}
    ).json()

    assert "Men tier B: 0 of 1" in partial["issues"] and partial["chances"] is None
    assert full["issues"] == [] and 0 <= full["chances"]["1"] <= full["chances"]["3"] <= 1
    assert full["expected_points"] > 0


def test_simulation_stream_converges_to_a_full_set_of_places(client: TestClient):
    stream = events(client.get("/api/stream/simulate", params={"team": "b", "sims": 2000, "batches": 4}))

    assert [e["type"] for e in stream] == ["start", "sample", "progress", "progress", "progress", "progress", "done"]
    first_place = sum(places[0] for places in stream[-2]["places"].values())
    assert first_place == pytest.approx(1.0)
    assert stream[-1]["impacts"]


def test_backtest_stream_runs_every_stage(client: TestClient):
    stream = events(
        client.get(
            "/api/stream/backtest",
            params={"team": "c", "sims": 1000, "scenarios": 40, "time_limit": 2, "event": "alpha"},
        )
    )

    stages = [e["stage"] for e in stream if e["type"] == "stage"]
    assert stages == ["prelock", "expected", "chance"]
    assert [e["label"] for e in stream if e["type"] == "row"][-1] == "c's real picks"


def test_data_errors_come_back_as_400(client: TestClient):
    response = client.get("/api/status", params={"event": "nope"})

    assert response.status_code == 400
    assert "matches 0 events" in response.json()["error"]


def test_outlooks_give_title_chances_that_sum_to_one():
    rows = [
        {"heat_id": "SF1", "round": "SF", "surfer_id": "a", "source": "", "score": ""},
        {"heat_id": "SF1", "round": "SF", "surfer_id": "b", "source": "", "score": ""},
        {"heat_id": "F", "round": "F", "surfer_id": "c", "source": "", "score": ""},
        {"heat_id": "F", "round": "F", "surfer_id": "", "source": "1st:SF1", "score": ""},
    ]
    genders = {"a": "M", "b": "M", "c": "M"}
    bracket = parse_heats(rows, genders)
    sim = simulate_event(
        [PendingHeat("SF1", "SF", "M", ("a", "b")), PendingHeat("F", "F", "M", ("c", Feed(1, "SF1")))],
        [],
        genders,
        {"M": ScoreDistribution(12.0, 4.0, 10)},
        max_heat_score=20.0,
        sims=4000,
        rng=np.random.default_rng(0),
    )

    outlooks = surfer_outlooks(bracket, sim, {}, genders)

    assert final_heats(bracket) == {"M": "F"}
    assert sum(o.win_event for o in outlooks.values()) == pytest.approx(1.0)
    assert outlooks["c"].heats["F"][0] == pytest.approx(1.0)
    assert outlooks["a"].heats["F"][0] == pytest.approx(outlooks["a"].heats["SF1"][1])
