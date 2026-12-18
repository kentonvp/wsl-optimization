import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from wsl_optimization.errors import DataError

PLACE_PATTERN = re.compile(r"(\d+)(?:st|nd|rd|th)")


@dataclass(frozen=True)
class Feed:
    place: int
    heat_id: str

    def __str__(self) -> str:
        return f"{_ordinal(self.place)}:{self.heat_id}"


@dataclass(frozen=True)
class Slot:
    surfer_id: str | None
    feed: Feed | None
    score: float | None
    place: int | None = None


@dataclass(frozen=True)
class Heat:
    heat_id: str
    round: str
    gender: str
    slots: tuple[Slot, ...]

    @property
    def is_complete(self) -> bool:
        return all(slot.surfer_id is not None and slot.score is not None for slot in self.slots)


@dataclass(frozen=True)
class PendingHeat:
    heat_id: str
    round: str
    gender: str
    entrants: tuple[str | Feed, ...]


@dataclass(frozen=True)
class PendingBye:
    """Surfers credited with the top score of a round that is still being surfed."""

    gender: str
    round: str
    surfers: tuple[str, ...]
    known_max: float
    heat_ids: tuple[str, ...]


class Bracket:
    def __init__(self, heats: list[Heat]) -> None:
        self.heats = heats
        self.rounds = _round_order(heats)
        self.finish_order = {heat.heat_id: _finish_order(heat) for heat in heats if heat.is_complete}
        self.byes = self._bye_rounds()
        self._check_fed_surfers()

    @property
    def is_complete(self) -> bool:
        return all(heat.is_complete for heat in self.heats)

    def as_drawn(self) -> "Bracket":
        """Return the bracket as it was published, with seeded surfers only and no results."""
        return Bracket(
            [
                replace(
                    heat,
                    slots=tuple(
                        Slot(surfer_id=slot.surfer_id if slot.feed is None else None, feed=slot.feed, score=None)
                        for slot in heat.slots
                    ),
                )
                for heat in self.heats
            ]
        )

    def entrant(self, slot: Slot) -> str | None:
        if slot.surfer_id is not None or slot.feed is None:
            return slot.surfer_id
        order = self.finish_order.get(slot.feed.heat_id)
        return order[slot.feed.place - 1] if order else None

    def points_so_far(self) -> dict[str, float]:
        points: dict[str, float] = {}
        for heat in self.heats:
            if heat.is_complete:
                for slot in heat.slots:
                    assert slot.surfer_id is not None and slot.score is not None
                    points[slot.surfer_id] = points.get(slot.surfer_id, 0.0) + slot.score
        for surfer, rounds in self.byes.items():
            gender = self._gender(surfer)
            for round_name in rounds:
                if self._round_is_complete(gender, round_name):
                    points[surfer] = points.get(surfer, 0.0) + self._round_max(gender, round_name)
        return points

    def pending_heats(self) -> list[PendingHeat]:
        return [
            PendingHeat(
                heat_id=heat.heat_id,
                round=heat.round,
                gender=heat.gender,
                entrants=tuple(self._pending_entrant(slot) for slot in heat.slots),
            )
            for heat in self.heats
            if not heat.is_complete
        ]

    def pending_byes(self) -> list[PendingBye]:
        pending = []
        for gender, rounds in self.rounds.items():
            for round_name in rounds:
                if self._round_is_complete(gender, round_name):
                    continue
                surfers = tuple(
                    s for s, bye_rounds in self.byes.items() if round_name in bye_rounds and self._gender(s) == gender
                )
                if surfers:
                    pending.append(
                        PendingBye(
                            gender=gender,
                            round=round_name,
                            surfers=surfers,
                            known_max=self._round_max(gender, round_name),
                            heat_ids=tuple(h.heat_id for h in self._heats_in(gender, round_name) if not h.is_complete),
                        )
                    )
        return pending

    def completed_scores_by_round(self) -> dict[tuple[str, str], list[tuple[str, float]]]:
        """Group the scores of completed heats that were actually surfed by gender and round."""
        scores: dict[tuple[str, str], list[tuple[str, float]]] = {}
        for gender, rounds in self.rounds.items():
            for round_name in rounds:
                pairs = [
                    (slot.surfer_id, slot.score)
                    for heat in self._heats_in(gender, round_name)
                    if heat.is_complete and any(slot.score for slot in heat.slots)
                    for slot in heat.slots
                    if slot.surfer_id is not None and slot.score is not None
                ]
                if pairs:
                    scores[gender, round_name] = pairs
        return scores

    def surfers(self) -> set[str]:
        return {s for heat in self.heats for slot in heat.slots if (s := self.entrant(slot)) is not None}

    def _pending_entrant(self, slot: Slot) -> str | Feed:
        entrant = self.entrant(slot)
        if entrant is not None:
            return entrant
        assert slot.feed is not None
        return slot.feed

    def _heats_in(self, gender: str, round_name: str) -> list[Heat]:
        return [heat for heat in self.heats if heat.gender == gender and heat.round == round_name]

    def _round_is_complete(self, gender: str, round_name: str) -> bool:
        return all(heat.is_complete for heat in self._heats_in(gender, round_name))

    def _round_max(self, gender: str, round_name: str) -> float:
        scores = [
            slot.score
            for heat in self._heats_in(gender, round_name)
            if heat.is_complete
            for slot in heat.slots
            if slot.score is not None
        ]
        return max(scores, default=0.0)

    def _gender(self, surfer: str) -> str:
        return next(heat.gender for heat in self.heats for slot in heat.slots if self.entrant(slot) == surfer)

    def _bye_rounds(self) -> dict[str, list[str]]:
        byes: dict[str, list[str]] = {}
        for heat in self.heats:
            for slot in heat.slots:
                if slot.feed is None and slot.surfer_id is not None:
                    rounds = self.rounds[heat.gender]
                    earlier = rounds[: rounds.index(heat.round)]
                    if earlier:
                        byes[slot.surfer_id] = earlier
        return byes

    def _check_fed_surfers(self) -> None:
        tied = {heat.heat_id for heat in self.heats if heat.is_complete and _is_tied(heat)}
        for heat in self.heats:
            for slot in heat.slots:
                if slot.feed is not None and slot.feed.heat_id in tied:
                    raise DataError(
                        f"heat {slot.feed.heat_id}: tied scores decide who advances; "
                        "add a place column for the countback"
                    )
                if slot.feed is None or slot.surfer_id is None:
                    continue
                order = self.finish_order.get(slot.feed.heat_id)
                if order is None:
                    raise DataError(
                        f"heat {heat.heat_id}: {slot.surfer_id} can't come from {slot.feed} "
                        "before that heat is complete"
                    )
                if order[slot.feed.place - 1] != slot.surfer_id:
                    raise DataError(
                        f"heat {heat.heat_id}: {slot.feed} is {order[slot.feed.place - 1]}, not {slot.surfer_id}"
                    )


def parse_heats(rows: Sequence[Mapping[str, str]], genders: Mapping[str, str]) -> Bracket:
    grouped: dict[str, list[Mapping[str, str]]] = {}
    for row in rows:
        grouped.setdefault(row["heat_id"], []).append(row)

    heats: dict[str, Heat] = {}
    used_feeds: set[Feed] = set()
    seeded: set[str] = set()
    for heat_id, heat_rows in grouped.items():
        round_names = {row["round"] for row in heat_rows}
        if len(round_names) != 1:
            raise DataError(f"heat {heat_id}: rows disagree on the round ({sorted(round_names)})")
        slots = tuple(_parse_slot(heat_id, row, genders, heats) for row in heat_rows)
        for slot in slots:
            if slot.feed is not None:
                if slot.feed in used_feeds:
                    raise DataError(f"heat {heat_id}: {slot.feed} already feeds another slot")
                used_feeds.add(slot.feed)
            elif slot.surfer_id is not None:
                if slot.surfer_id in seeded:
                    raise DataError(f"heat {heat_id}: {slot.surfer_id} is seeded into more than one heat")
                seeded.add(slot.surfer_id)
        surfer_ids = [slot.surfer_id for slot in slots if slot.surfer_id is not None]
        if len(surfer_ids) != len(set(surfer_ids)):
            raise DataError(f"heat {heat_id}: a surfer appears twice")
        heats[heat_id] = Heat(heat_id, round_names.pop(), _heat_gender(heat_id, slots, genders, heats), slots)
    return Bracket(list(heats.values()))


def parse_feed(text: str) -> Feed:
    place_text, separator, heat_id = text.partition(":")
    if place_text == "winner":
        place_text = "1st"
    match = PLACE_PATTERN.fullmatch(place_text)
    if not separator or not heat_id or match is None:
        raise DataError(f"source {text!r} should look like 1st:<heat_id>")
    return Feed(int(match.group(1)), heat_id)


def _parse_slot(heat_id: str, row: Mapping[str, str], genders: Mapping[str, str], earlier: dict[str, Heat]) -> Slot:
    surfer_id = (row.get("surfer_id") or "").strip() or None
    source = (row.get("source") or "").strip()
    score_text = (row.get("score") or "").strip()
    place_text = (row.get("place") or "").strip()
    feed = parse_feed(source) if source else None

    if surfer_id is not None and surfer_id not in genders:
        raise DataError(f"heat {heat_id}: {surfer_id} is not in surfers.csv")
    if surfer_id is None and feed is None:
        raise DataError(f"heat {heat_id}: every slot needs a surfer_id or a source")
    if surfer_id is None and score_text:
        raise DataError(f"heat {heat_id}: a score needs the surfer_id who posted it")
    if feed is not None:
        feeder = earlier.get(feed.heat_id)
        if feeder is None:
            raise DataError(f"heat {heat_id}: {feed} must name a heat listed above it")
        if feed.place > len(feeder.slots):
            raise DataError(f"heat {heat_id}: {feed.heat_id} has no {_ordinal(feed.place)} place")
    return Slot(
        surfer_id=surfer_id,
        feed=feed,
        score=float(score_text) if score_text else None,
        place=int(place_text) if place_text else None,
    )


def _heat_gender(heat_id: str, slots: tuple[Slot, ...], genders: Mapping[str, str], earlier: dict[str, Heat]) -> str:
    found = {genders[slot.surfer_id] for slot in slots if slot.surfer_id is not None}
    found |= {earlier[slot.feed.heat_id].gender for slot in slots if slot.feed is not None}
    if len(found) != 1:
        raise DataError(f"heat {heat_id}: mixes genders {sorted(found)}")
    return found.pop()


def _round_order(heats: list[Heat]) -> dict[str, list[str]]:
    rounds: dict[str, list[str]] = {}
    for heat in heats:
        gender_rounds = rounds.setdefault(heat.gender, [])
        if heat.round not in gender_rounds:
            gender_rounds.append(heat.round)
    return rounds


def _finish_order(heat: Heat) -> list[str]:
    slots = [slot for slot in heat.slots if slot.surfer_id is not None and slot.score is not None]
    if any(slot.place is not None for slot in slots):
        places = sorted(slot.place for slot in slots if slot.place is not None)
        if places != list(range(1, len(slots) + 1)):
            raise DataError(f"heat {heat.heat_id}: place must be filled 1..{len(slots)} for every surfer")
        return [slot.surfer_id for slot in sorted(slots, key=lambda slot: slot.place or 0) if slot.surfer_id]
    return [
        slot.surfer_id for slot in sorted(slots, key=lambda slot: slot.score or 0.0, reverse=True) if slot.surfer_id
    ]


def _is_tied(heat: Heat) -> bool:
    scores = [slot.score for slot in heat.slots]
    return all(slot.place is None for slot in heat.slots) and len(set(scores)) != len(scores)


def _ordinal(n: int) -> str:
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"
