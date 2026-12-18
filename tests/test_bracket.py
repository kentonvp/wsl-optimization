import pytest

from wsl_optimization.bracket import Feed, parse_heats
from wsl_optimization.errors import DataError

GENDERS = {s: "M" for s in "abcdefxyz"} | {"w": "W"}
COLUMNS = ["heat_id", "round", "surfer_id", "source", "score", "place"]


def bracket(text: str):

    rows: list[dict[str, str]] = []
    for line in text.strip().splitlines():
        values = line.split(",")
        rows.append(dict(zip(COLUMNS, values + [""] * (len(COLUMNS) - len(values)), strict=True)))
    return parse_heats(rows, GENDERS)


def test_finish_order_follows_scores():
    b = bracket("H1,R1,a,,9.5\nH1,R1,b,,12.0\nH1,R1,c,,3.0")

    assert b.finish_order["H1"] == ["b", "a", "c"]


def test_place_column_breaks_a_tie():
    b = bracket("H1,R1,a,,10.0,2\nH1,R1,b,,10.0,1")

    assert b.finish_order["H1"] == ["b", "a"]


def test_tie_that_decides_who_advances_needs_a_place():
    with pytest.raises(DataError, match="tied scores decide who advances"):
        bracket("H1,R1,a,,10.0\nH1,R1,b,,10.0\nF,F,,1st:H1,\nF,F,c,,")


def test_tie_in_a_heat_nobody_advances_from_is_fine():
    assert bracket("F,F,a,,10.0\nF,F,b,,10.0").is_complete


def test_fed_slot_resolves_to_the_feeder_finisher():
    b = bracket("H1,R1,a,,9\nH1,R1,b,,5\nH2,R2,,1st:H1,\nH2,R2,c,,")

    assert [h.heat_id for h in b.pending_heats()] == ["H2"]
    assert b.pending_heats()[0].entrants == ("a", "c")


def test_fed_slot_must_name_the_surfer_who_finished_there():
    with pytest.raises(DataError, match="1st:H1 is a, not b"):
        bracket("H1,R1,a,,9\nH1,R1,b,,5\nH2,R2,b,1st:H1,\nH2,R2,c,,")


def test_source_must_name_an_earlier_heat():
    with pytest.raises(DataError, match="listed above"):
        bracket("H2,R2,,1st:H1,\nH2,R2,c,,\nH1,R1,a,,\nH1,R1,b,,")


def test_a_place_can_feed_only_one_slot():
    with pytest.raises(DataError, match="already feeds"):
        bracket("H1,R1,a,,\nH1,R1,b,,\nH2,R2,,1st:H1,\nH2,R2,c,,\nH3,R2,,1st:H1,\nH3,R2,d,,")


def test_heat_cannot_mix_genders():
    with pytest.raises(DataError, match="mixes genders"):
        bracket("H1,R1,a,,\nH1,R1,w,,")


def test_seeded_surfer_gets_the_top_score_of_each_round_they_skip():
    b = bracket("H1,R1,a,,9\nH1,R1,b,,5\nH0,R1,x,,13\nH0,R1,y,,2\nH2,R2,c,,7\nH2,R2,a,1st:H1,6")

    assert b.byes == {"c": ["R1"]}
    assert b.points_so_far()["c"] == pytest.approx(13 + 7)


def test_bye_for_a_round_still_in_progress_is_pending():
    b = bracket("H0,R1,x,,13\nH0,R1,y,,2\nH1,R1,a,,\nH1,R1,b,,\nH2,R2,c,,\nH2,R2,,1st:H1,")

    [bye] = b.pending_byes()
    assert (bye.round, bye.surfers, bye.known_max, bye.heat_ids) == ("R1", ("c",), 13.0, ("H1",))
    assert "c" not in b.points_so_far()


def test_three_surfer_heat_can_send_two_surfers_on():
    b = bracket("H1,R1,a,,\nH1,R1,b,,\nH1,R1,c,,\nF,F,,1st:H1,\nF,F,,2nd:H1,")

    assert b.pending_heats()[1].entrants == (Feed(1, "H1"), Feed(2, "H1"))


def test_as_drawn_keeps_seeded_surfers_and_drops_every_result():
    drawn = bracket("H1,R1,a,,9\nH1,R1,b,,5\nH2,R2,a,1st:H1,7\nH2,R2,c,,8").as_drawn()

    assert not any(heat.is_complete for heat in drawn.heats)
    assert [h.entrants for h in drawn.pending_heats()] == [("a", "b"), (Feed(1, "H1"), "c")]


def test_a_heat_nobody_surfed_is_left_out_of_form_and_score_levels():
    b = bracket("H1,R1,a,,9\nH1,R1,b,,5\nH2,R1,c,,0.00,1\nH2,R1,d,,0.00,2")

    assert b.completed_scores_by_round() == {("M", "R1"): [("a", 9.0), ("b", 5.0)]}
