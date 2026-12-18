import csv
import json
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from wsl_optimization.bracket import Bracket, parse_heats
from wsl_optimization.errors import DataError

GENDER_BY_SIDE = {"men": "M", "women": "W"}
WAVES = ("right", "mostly-right", "both", "mostly-left", "left")
DEFAULT_TIERS = {"M": [8, 20, 8], "W": [8, 8, 8]}


@dataclass(frozen=True)
class Surfers:
    names: dict[str, str]
    genders: dict[str, str]


@dataclass(frozen=True)
class Settings:
    max_heat_score: float = 20.0
    picks_per_tier: int = 2
    power_surfer_weight: int = 2
    tiers: dict[str, list[int]] = field(default_factory=lambda: dict(DEFAULT_TIERS))
    min_recent_scores: int = 12
    score_prior: dict[str, tuple[float, float]] = field(default_factory=dict)
    rating_prior_heats: float = 6.0
    rating_event_decay: float = 0.8
    counted_results: int | None = None
    replacements: frozenset[str] = frozenset()


@dataclass(frozen=True)
class EventConfig:
    event_id: str
    name: str
    multiplier: float
    format: str | None
    tiers: dict[str, list[int]]
    wave: str | None = None


@dataclass(frozen=True)
class Event:
    config: EventConfig
    bracket: Bracket | None
    picks: dict[str, dict[str, int]] | None
    earlier_scores: dict[str, float]
    adjustments: dict[str, float]
    app_event_points: dict[str, float]
    tiers: dict[str, str]

    @property
    def event_id(self) -> str:
        return self.config.event_id

    @property
    def is_complete(self) -> bool:
        return self.bracket is not None and self.bracket.is_complete

    def points_so_far(self) -> dict[str, float]:
        points = dict(self.earlier_scores)
        if self.bracket is not None:
            for surfer, score in self.bracket.points_so_far().items():
                points[surfer] = points.get(surfer, 0.0) + score
        return points

    def team_points_so_far(self) -> dict[str, float]:
        surfer_points = self.points_so_far()
        return {
            team: app_rounded(self.config.multiplier * sum(w * surfer_points.get(s, 0.0) for s, w in weights.items()))
            for team, weights in (self.picks or {}).items()
        }


@dataclass(frozen=True)
class Season:
    year: str
    root: Path
    surfers: Surfers
    settings: Settings
    events: list[Event]
    standings_before: str
    starting_points: dict[str, float]
    rankings: dict[str, int]
    my_team: str | None
    ranking_points: dict[str, dict[str, float]] = field(default_factory=dict)

    @property
    def teams(self) -> list[str]:
        return list(self.starting_points)

    def event(self, key: str | None = None) -> Event:
        if key is None:
            drawn = [event for event in self.events if event.bracket is not None]
            if not drawn:
                raise DataError(f"no event in {self.year} has a heats.csv yet")
            return drawn[-1]
        matches = [event for event in self.events if event.event_id == key] or [
            event for event in self.events if key in event.event_id
        ]
        if len(matches) != 1:
            raise DataError(f"{key!r} matches {len(matches)} events; use one of {[e.event_id for e in self.events]}")
        return matches[0]

    def standings_before_event(self, event: Event) -> dict[str, float]:
        ids = [e.event_id for e in self.events]
        start, end = ids.index(self.standings_before), ids.index(event.event_id)
        if end < start:
            raise DataError(
                f"standings.csv holds totals before {self.standings_before}, which is after {event.event_id}"
            )
        totals = dict(self.starting_points)
        for earlier in self.events[start:end]:
            if not earlier.is_complete or earlier.picks is None:
                raise DataError(
                    f"{earlier.event_id} needs a complete heats.csv and picks.json to carry standings forward"
                )
            for team, points in earlier.team_points_so_far().items():
                totals[team] += points
        return totals

    def has_standings_before(self, event: Event) -> bool:
        ids = [e.event_id for e in self.events]
        return ids.index(event.event_id) >= ids.index(self.standings_before)

    def current_totals(self, event: Event) -> dict[str, float]:
        totals = self.standings_before_event(event)
        for team, points in event.team_points_so_far().items():
            totals[team] += points
        return totals

    def latest_picks_before(self, event: Event) -> dict[str, dict[str, int]]:
        """Find each team's most recent picks from events before `event`."""
        latest: dict[str, dict[str, int]] = {}
        for earlier in self.events[: self.events.index(event)]:
            latest.update(earlier.picks or {})
        return latest


def app_rounded(points: float) -> float:
    """Round to the cent the way the fantasy app does: half up."""
    return float(Decimal(repr(round(points, 6))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def load_season(data_dir: Path, year: str | None = None) -> Season:
    year = year or _latest_year(data_dir)
    root = data_dir / year
    surfers = _load_surfers(data_dir / "surfers.csv")
    config = tomllib.loads((root / "season.toml").read_text())
    settings = _settings(config)
    starting_points = {row["team"]: float(row["points"]) for row in read_csv(root / "standings.csv")}

    events = [
        _load_event(root / "events" / raw["id"], _event_config(raw, settings), surfers, settings, starting_points)
        for raw in config.get("events", [])
    ]
    standings_before = config.get("standings_before", events[0].event_id if events else "")
    if standings_before not in [event.event_id for event in events]:
        raise DataError(f"season.toml: standings_before {standings_before!r} is not one of the [[events]]")

    rankings_path = root / "rankings.csv"
    rankings = {}
    if rankings_path.exists():
        rankings = {row["surfer_id"]: int(row["rank"]) for row in read_csv(rankings_path)}
        _check_known(rankings, surfers, "rankings.csv")

    ranking_points = _ranking_points(root / "ranking_points.csv", surfers, [e.event_id for e in events])
    _check_known(settings.replacements, surfers, "season.toml [rankings] replacements")

    my_team = config.get("my_team")
    if my_team is not None and my_team not in starting_points:
        raise DataError(f"season.toml: my_team {my_team!r} is not in standings.csv")
    return Season(
        year=year,
        root=root,
        surfers=surfers,
        settings=settings,
        events=events,
        standings_before=standings_before,
        starting_points=starting_points,
        rankings=rankings,
        my_team=my_team,
        ranking_points=ranking_points,
    )


def _ranking_points(path: Path, surfers: Surfers, event_ids: list[str]) -> dict[str, dict[str, float]]:
    points: dict[str, dict[str, float]] = {}
    if not path.exists():
        return points
    for row in read_csv(path):
        surfer, event_id = row["surfer_id"], row["event_id"]
        if event_id not in event_ids:
            raise DataError(f"ranking_points.csv: {event_id!r} is not one of the [[events]]")
        if event_id in points.get(surfer, {}):
            raise DataError(f"ranking_points.csv: {surfer} has two results for {event_id}")
        points.setdefault(surfer, {})[event_id] = float(row["points"])
    _check_known(points, surfers, "ranking_points.csv")
    return points


def _latest_year(data_dir: Path) -> str:
    years = sorted(p.name for p in data_dir.iterdir() if (p / "season.toml").exists())
    if not years:
        raise DataError(f"no season folder with a season.toml under {data_dir}")
    return years[-1]


def _settings(config: dict) -> Settings:
    picks = config.get("picks", {})
    ratings = config.get("ratings", {})
    score_model = config.get("score_model", {})
    rankings = config.get("rankings", {})
    return Settings(
        max_heat_score=float(config.get("max_heat_score", 20.0)),
        picks_per_tier=int(picks.get("per_tier", 2)),
        power_surfer_weight=int(picks.get("power_surfer_weight", 2)),
        tiers=picks.get("tiers", dict(DEFAULT_TIERS)),
        min_recent_scores=int(score_model.get("min_recent_scores", 12)),
        score_prior={g: (float(v["mean"]), float(v["sd"])) for g, v in score_model.get("prior", {}).items()},
        rating_prior_heats=float(ratings.get("prior_heats", 6.0)),
        rating_event_decay=float(ratings.get("event_decay", 0.8)),
        counted_results=int(rankings["counted_results"]) if "counted_results" in rankings else None,
        replacements=frozenset(rankings.get("replacements", [])),
    )


def _event_config(raw: dict, settings: Settings) -> EventConfig:
    wave = raw.get("wave")
    if wave is not None and wave not in WAVES:
        raise DataError(f"season.toml: {raw['id']} wave {wave!r} should be one of {list(WAVES)}")
    return EventConfig(
        wave=wave,
        event_id=raw["id"],
        name=raw.get("name", raw["id"]),
        multiplier=float(raw.get("multiplier", 1.0)),
        format=raw.get("format"),
        tiers=raw.get("tiers", settings.tiers),
    )


def _load_event(
    folder: Path, config: EventConfig, surfers: Surfers, settings: Settings, teams: dict[str, float]
) -> Event:
    def optional(name: str) -> list[dict[str, str]] | None:
        path = folder / name
        return read_csv(path) if path.exists() else None

    heat_rows = optional("heats.csv")
    picks_path = folder / "picks.json"
    picks = None
    if picks_path.exists():
        raw_picks = json.loads(picks_path.read_text())
        unknown = set(raw_picks) - set(teams)
        if unknown:
            raise DataError(f"{config.event_id}/picks.json: teams not in standings.csv: {sorted(unknown)}")
        picks = {team: _team_weights(team, raw_picks.get(team, {}), surfers, settings) for team in teams}

    earlier: dict[str, float] = {}
    for row in optional("earlier_round_scores.csv") or []:
        _check_known([row["surfer_id"]], surfers, f"{config.event_id}/earlier_round_scores.csv")
        earlier[row["surfer_id"]] = earlier.get(row["surfer_id"], 0.0) + float(row["score"])

    return Event(
        config=config,
        bracket=parse_heats(heat_rows, surfers.genders) if heat_rows is not None else None,
        picks=picks,
        earlier_scores=earlier,
        adjustments=_per_surfer(optional("rating_adjustments.csv"), "points", surfers, config.event_id),
        app_event_points={row["team"]: float(row["event_points"]) for row in optional("app_event_points.csv") or []},
        tiers={row["surfer_id"]: row["tier"] for row in optional("field.csv") or []},
    )


def _team_weights(team: str, sides: dict, surfers: Surfers, settings: Settings) -> dict[str, int]:
    team_size = settings.picks_per_tier * len(next(iter(settings.tiers.values())))
    weights: dict[str, int] = {}
    for side_name, gender in GENDER_BY_SIDE.items():
        side = sides.get(side_name)
        if side is None:
            continue
        surfer_ids = side["surfers"]
        if len(set(surfer_ids)) != team_size:
            raise DataError(f"{team} {side_name}: expected {team_size} distinct surfers, got {surfer_ids}")
        if side["power"] not in surfer_ids:
            raise DataError(f"{team} {side_name}: power surfer {side['power']} is not on the team")
        for surfer_id in surfer_ids:
            if surfers.genders.get(surfer_id) != gender:
                raise DataError(f"{team} {side_name}: {surfer_id} is not a {gender} surfer in surfers.csv")
            weights[surfer_id] = settings.power_surfer_weight if surfer_id == side["power"] else 1
    return weights


def _per_surfer(rows: list[dict[str, str]] | None, column: str, surfers: Surfers, where: str) -> dict[str, float]:
    values: dict[str, float] = {}
    for row in rows or []:
        surfer_id = row["surfer_id"]
        if surfer_id in values:
            raise DataError(f"{where}: {surfer_id} is listed more than once")
        values[surfer_id] = float(row[column])
    _check_known(values, surfers, where)
    return values


def _check_known(surfer_ids: Iterable[str], surfers: Surfers, where: str) -> None:
    unknown = sorted(set(surfer_ids) - set(surfers.genders))
    if unknown:
        raise DataError(f"{where}: not in surfers.csv: {unknown}")


def _load_surfers(path: Path) -> Surfers:
    rows = read_csv(path)
    return Surfers(
        names={row["surfer_id"]: row["name"] for row in rows},
        genders={row["surfer_id"]: row["gender"] for row in rows},
    )


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as file:
        return list(csv.DictReader(file))


def bracket_history(data_dir: Path, season: Season, event: Event) -> list[Bracket]:
    """List the brackets from `event` back through every earlier event and season, newest first."""
    events = season.events[: season.events.index(event) + 1]
    history = [e.bracket for e in reversed(events) if e.bracket is not None]
    earlier_years = sorted(
        (p.name for p in data_dir.iterdir() if (p / "season.toml").exists() and p.name < season.year), reverse=True
    )
    for year in earlier_years:
        history += [e.bracket for e in reversed(load_season(data_dir, year).events) if e.bracket is not None]
    return history
