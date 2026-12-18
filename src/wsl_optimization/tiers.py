from dataclasses import dataclass

from wsl_optimization.bracket import Bracket
from wsl_optimization.scaffold import TIER_LETTERS
from wsl_optimization.season import Event, Season


@dataclass(frozen=True)
class EventTiers:
    tiers: dict[str, str]
    guessed: frozenset[str]
    source: str


@dataclass(frozen=True)
class SeedBand:
    entry: int
    low: int
    high: int

    def ahead_of(self, other: "SeedBand") -> bool:
        return self.entry > other.entry or (self.entry == other.entry and self.high < other.low)


def event_tiers(season: Season, event: Event) -> EventTiers:
    """Give each drawn surfer a tier: as recorded in field.csv, else from the rankings before the event."""
    if event.tiers:
        return EventTiers(dict(event.tiers), frozenset(), "field.csv")
    if not season.ranking_points or event.bracket is None:
        return EventTiers({}, frozenset(), "none")

    points = ranking_before(season, event)
    tiers: dict[str, str] = {}
    guessed: set[str] = set()
    for gender in event.bracket.rounds:
        ranked = {s: p for s, p in points.items() if season.surfers.genders[s] == gender}
        bands = seed_bands(event.bracket, gender, ranked)
        gender_tiers, gender_guessed = _rank_tiers(
            ranked, bands, season.settings.replacements, event.config.tiers[gender]
        )
        tiers |= gender_tiers
        guessed |= gender_guessed
    return EventTiers(tiers, frozenset(guessed), "rankings")


def _rank_tiers(
    ranked: dict[str, float], bands: dict[str, SeedBand], replacements: frozenset[str], sizes: list[int]
) -> tuple[dict[str, str], set[str]]:
    comparable = {s: band for s, band in bands.items() if s in ranked and s not in replacements}
    trusted = draw_agrees(comparable, ranked)

    def ahead(a: str, b: str) -> bool:
        if ranked[a] != ranked[b]:
            return ranked[a] > ranked[b]
        return trusted and a in comparable and b in comparable and comparable[a].ahead_of(comparable[b])

    order = sorted(ranked, key=lambda s: (-ranked[s], *_band_sort_key(comparable.get(s)), s))
    tiers: dict[str, str] = {}
    guessed: set[str] = set()
    for surfer in bands:
        if surfer in replacements or surfer not in ranked:
            tiers[surfer] = TIER_LETTERS[len(sizes) - 1]
            continue
        tiers[surfer] = _tier_at(order.index(surfer), sizes)
        highest = sum(ahead(other, surfer) for other in ranked if other != surfer)
        lowest = len(ranked) - 1 - sum(ahead(surfer, other) for other in ranked if other != surfer)
        if _tier_at(highest, sizes) != _tier_at(lowest, sizes):
            guessed.add(surfer)
    return tiers, guessed


def ranking_before(season: Season, event: Event) -> dict[str, float]:
    """Total each surfer's counted ranking points from the events before `event`."""
    ids = [e.event_id for e in season.events]
    earlier = set(ids[: ids.index(event.event_id)])
    counted = season.settings.counted_results
    totals: dict[str, float] = {}
    for surfer, results in season.ranking_points.items():
        best = sorted((p for event_id, p in results.items() if event_id in earlier), reverse=True)
        totals[surfer] = sum(best[:counted] if counted is not None else best)
    return totals


def seed_bands(bracket: Bracket, gender: str, points: dict[str, float]) -> dict[str, SeedBand]:
    """Place each seeded surfer in the band of seeds the draw puts them in, highest entry round first."""
    rounds = bracket.rounds[gender]
    bands: dict[str, SeedBand] = {}
    for heat in bracket.heats:
        if heat.gender != gender:
            continue
        seeded = [slot.surfer_id for slot in heat.slots if slot.feed is None and slot.surfer_id is not None]
        faces_winner = any(slot.feed is not None for slot in heat.slots)
        entry = rounds.index(heat.round)
        for surfer in seeded:
            if surfer in bands:
                continue
            if faces_winner:
                bands[surfer] = SeedBand(entry, 0, 0)
                continue
            mine = points.get(surfer, 0.0)
            above = sum(points.get(other, 0.0) > mine for other in seeded)
            not_below = sum(points.get(other, 0.0) >= mine for other in seeded)
            bands[surfer] = SeedBand(entry, 1 + above, not_below)
    return bands


def draw_agrees(bands: dict[str, SeedBand], points: dict[str, float]) -> bool:
    return not any(bands[a].ahead_of(bands[b]) and points[a] < points[b] for a in bands for b in bands)


def _band_sort_key(band: SeedBand | None) -> tuple[float, float]:
    if band is None:
        return (float("inf"), float("inf"))
    return (-band.entry, (band.low + band.high) / 2)


def _tier_at(position: int, sizes: list[int]) -> str:
    bound = 0
    for index, size in enumerate(sizes):
        bound += size
        if position < bound:
            return TIER_LETTERS[index]
    return TIER_LETTERS[len(sizes) - 1]
