import csv
import re
from pathlib import Path

from wsl_optimization.errors import DataError
from wsl_optimization.season import Event, Season, read_csv

SEED_PATTERN = re.compile(r"seed:(?P<gender>[A-Za-z]+):(?P<seed>\d+)")
TIER_LETTERS = "ABCDEFGH"
HEAT_COLUMNS = ["heat_id", "round", "surfer_id", "source", "score"]


def template_rows(season: Season, event: Event) -> list[dict[str, str]]:
    if event.config.format is None:
        raise DataError(f"season.toml: {event.event_id} needs a format to draw it from a template")
    path = season.root / "formats" / f"{event.config.format}.csv"
    if not path.exists():
        raise DataError(f"no format template at {path}")
    return read_csv(path)


def seeded_draw(season: Season, event: Event) -> tuple[list[dict[str, str]], dict[str, str]]:
    """Fill the event's format template with surfers in ranking order and assign their tiers."""
    rows = template_rows(season, event)
    needed: dict[str, int] = {}
    for row in rows:
        if match := SEED_PATTERN.fullmatch(row.get("surfer_id", "")):
            gender, seed = match["gender"], int(match["seed"])
            needed[gender] = max(needed.get(gender, 0), seed)

    seeds = {gender: _ranked(season, gender, count) for gender, count in needed.items()}
    filled = []
    for row in rows:
        surfer_id = row.get("surfer_id", "")
        if match := SEED_PATTERN.fullmatch(surfer_id):
            surfer_id = seeds[match["gender"]][int(match["seed"]) - 1]
        filled.append({column: row.get(column, "") for column in HEAT_COLUMNS} | {"surfer_id": surfer_id})
    return filled, tiers_by_seed(seeds, event.config.tiers)


def tiers_by_seed(seeds: dict[str, list[str]], tier_sizes: dict[str, list[int]]) -> dict[str, str]:
    tiers: dict[str, str] = {}
    for gender, ordered in seeds.items():
        boundaries = [sum(tier_sizes[gender][: i + 1]) for i in range(len(tier_sizes[gender]))]
        for position, surfer in enumerate(ordered):
            tier = next((i for i, bound in enumerate(boundaries) if position < bound), len(boundaries) - 1)
            tiers[surfer] = TIER_LETTERS[tier]
    return tiers


def write_event_files(folder: Path, heat_rows: list[dict[str, str]], tiers: dict[str, str]) -> list[Path]:
    targets = [folder / "heats.csv", folder / "field.csv"]
    existing = [path for path in targets if path.exists()]
    if existing:
        raise DataError(f"refusing to overwrite {', '.join(str(p) for p in existing)}")
    folder.mkdir(parents=True, exist_ok=True)
    with targets[0].open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=HEAT_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(heat_rows)
    with targets[1].open("w", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["surfer_id", "tier"])
        writer.writerows(tiers.items())
    return targets


def _ranked(season: Season, gender: str, count: int) -> list[str]:
    ranked = sorted(
        (s for s in season.rankings if season.surfers.genders[s] == gender), key=lambda s: season.rankings[s]
    )
    if len(ranked) < count:
        raise DataError(f"rankings.csv has {len(ranked)} {gender} surfers; the format needs {count}")
    return ranked[:count]
