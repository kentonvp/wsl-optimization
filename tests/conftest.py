import json
from pathlib import Path

import pytest

MEN = [f"m{i}" for i in range(1, 7)]
WOMEN = [f"w{i}" for i in range(1, 5)]

SEASON_TOML = """\
year = 2027
standings_before = "01-alpha"

[picks]
per_tier = 1
tiers = { M = [2, 2, 2], W = [1, 1, 2] }

[score_model]
min_recent_scores = 4
prior = { M = { mean = 12.0, sd = 4.0 }, W = { mean = 8.0, sd = 3.0 } }

[[events]]
id = "01-alpha"
name = "Alpha Pro"
format = "mini"

[[events]]
id = "02-beta"
name = "Beta Pro"
multiplier = 1.5
format = "mini"
"""

MINI_FORMAT = """\
heat_id,round,surfer_id,source,score
M-R1-H1,R1,seed:M:3,,
M-R1-H1,R1,seed:M:6,,
M-R1-H2,R1,seed:M:4,,
M-R1-H2,R1,seed:M:5,,
M-SF1,SF,seed:M:1,,
M-SF1,SF,,1st:M-R1-H1,
M-SF2,SF,seed:M:2,,
M-SF2,SF,,1st:M-R1-H2,
M-F,F,,1st:M-SF1,
M-F,F,,1st:M-SF2,
W-SF1,SF,seed:W:1,,
W-SF1,SF,seed:W:4,,
W-SF2,SF,seed:W:2,,
W-SF2,SF,seed:W:3,,
W-F,F,,1st:W-SF1,
W-F,F,,1st:W-SF2,
"""

ALPHA_HEATS = """\
heat_id,round,surfer_id,source,score
M-R1-H1,R1,m3,,14.00
M-R1-H1,R1,m6,,9.00
M-R1-H2,R1,m4,,8.00
M-R1-H2,R1,m5,,12.00
M-SF1,SF,m1,,
M-SF1,SF,m3,1st:M-R1-H1,
M-SF2,SF,m2,,
M-SF2,SF,m5,1st:M-R1-H2,
M-F,F,,1st:M-SF1,
M-F,F,,1st:M-SF2,
W-SF1,SF,w1,,7.00
W-SF1,SF,w4,,5.00
W-SF2,SF,w2,,6.00
W-SF2,SF,w3,,8.00
W-F,F,w1,1st:W-SF1,
W-F,F,w3,1st:W-SF2,
"""


def lineup(men: list[str], women: list[str]) -> dict:
    return {"men": {"surfers": men, "power": men[0]}, "women": {"surfers": women, "power": women[0]}}


ALPHA_PICKS = {
    "a": lineup(["m1", "m3", "m5"], ["w1", "w2", "w3"]),
    "b": lineup(["m2", "m4", "m6"], ["w3", "w2", "w4"]),
    "c": lineup(["m1", "m4", "m5"], ["w2", "w1", "w4"]),
}


@pytest.fixture
def league_dir(tmp_path: Path) -> Path:
    """Write a small two-event season whose first event is half surfed."""
    data = tmp_path / "data"
    season = data / "2027"
    (season / "formats").mkdir(parents=True)
    (season / "events/01-alpha").mkdir(parents=True)
    (data / "surfers.csv").write_text(
        "surfer_id,name,gender\n"
        + "".join(f"{s},Surfer {s},M\n" for s in MEN)
        + "".join(f"{s},Surfer {s},W\n" for s in WOMEN)
    )
    (season / "season.toml").write_text(SEASON_TOML)
    (season / "standings.csv").write_text("team,points\na,100.00\nb,90.00\nc,80.00\n")
    (season / "rankings.csv").write_text(
        "surfer_id,rank\n"
        + "".join(f"{s},{i}\n" for i, s in enumerate(MEN, 1))
        + "".join(f"{s},{i}\n" for i, s in enumerate(WOMEN, 1))
    )
    (season / "formats/mini.csv").write_text(MINI_FORMAT)
    (season / "events/01-alpha/heats.csv").write_text(ALPHA_HEATS)
    (season / "events/01-alpha/picks.json").write_text(json.dumps(ALPHA_PICKS))
    (season / "events/01-alpha/field.csv").write_text(
        "surfer_id,tier\nm1,A\nm2,A\nm3,B\nm4,B\nm5,C\nm6,C\nw1,A\nw2,B\nw3,C\nw4,C\n"
    )
    return data
