import json
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from wsl_optimization.backtest import judge_lineups, pre_lock_view
from wsl_optimization.errors import DataError
from wsl_optimization.forecast import forecast_season
from wsl_optimization.insights import surfer_outlooks
from wsl_optimization.perfect import perfect_team, shortfalls
from wsl_optimization.picks import Lineup
from wsl_optimization.planning import (
    LineupPlan,
    best_chance,
    chance_of_place,
    known_standings,
    plan_lineups,
    score_model,
)
from wsl_optimization.ratings import form_ratings
from wsl_optimization.scenario import best_scenario
from wsl_optimization.season import Event, Season, bracket_history, load_season
from wsl_optimization.simulate import (
    LeagueSimulation,
    chance_to_beat_average,
    event_surfers,
    finishing_places,
    heat_impacts,
    project_league,
    simulate_event,
)
from wsl_optimization.tiers import event_tiers

STATIC = Path(__file__).parent / "static"
TIE_TOLERANCE = 0.005
PLAN_CACHE_SIZE = 8
SOLVE_TICK_SECONDS = 0.5
PLACES_SHOWN = 3


class LineupRequest(BaseModel):
    season: str | None = None
    event: str | None = None
    prelock: bool = False
    team: str
    lineup: dict[str, list[str]]
    power: dict[str, str | None]
    sims: int = 20_000
    seed: int = 0


def create_app(data_dir: Path) -> FastAPI:
    """Build the web app that serves the league analyses for the data in `data_dir`."""
    app = FastAPI(title="WSL Fantasy League Analysis")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    plans: dict[tuple, tuple[Season, Event, LineupPlan]] = {}

    @app.exception_handler(DataError)
    @app.exception_handler(ValueError)
    async def data_error(_: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"error": str(error)}, status_code=400)

    def load(season: str | None, event: str | None, prelock: bool = False) -> tuple[Season, Event]:
        loaded = load_season(data_dir, season)
        chosen = loaded.event(event)
        return pre_lock_view(loaded, chosen) if prelock else (loaded, chosen)

    def cached_plan(season: str | None, event: str | None, prelock: bool, team: str, sims: int, seed: int):
        key = (season, event, prelock, team, sims, seed)
        if key not in plans:
            loaded, chosen = load(season, event, prelock)
            if len(plans) >= PLAN_CACHE_SIZE:
                plans.pop(next(iter(plans)))
            plans[key] = (
                loaded,
                chosen,
                plan_lineups(
                    data_dir,
                    loaded,
                    chosen,
                    team,
                    place=None,
                    sims=sims,
                    seed=seed,
                    scenarios=0,
                    time_limit=0,
                    coin_flip=False,
                ),
            )
        return plans[key]

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/api/meta")
    def meta(season: str | None = None) -> dict:
        loaded = load_season(data_dir, season)
        years = sorted(p.name for p in data_dir.iterdir() if (p / "season.toml").exists())
        drawn = [e for e in loaded.events if e.bracket is not None]
        return {
            "seasons": years,
            "season": loaded.year,
            "events": [_event_info(e) for e in loaded.events],
            "default_event": drawn[-1].event_id if drawn else None,
            "teams": loaded.teams,
            "my_team": loaded.my_team,
            "picks_per_tier": loaded.settings.picks_per_tier,
            "power_weight": loaded.settings.power_surfer_weight,
        }

    @app.get("/api/status")
    def status(season: str | None = None, event: str | None = None) -> dict:
        loaded, chosen = load(season, event)
        bracket = chosen.bracket
        before = loaded.standings_before_event(chosen)
        so_far = chosen.team_points_so_far()
        totals = loaded.current_totals(chosen)
        mismatches = [
            {"team": t, "computed": so_far.get(t, 0.0), "shown": shown}
            for t, shown in chosen.app_event_points.items()
            if abs(so_far.get(t, 0.0) - shown) > TIE_TOLERANCE
        ]
        return {
            "event": _event_info(chosen),
            "heats_complete": sum(h.is_complete for h in bracket.heats) if bracket else 0,
            "heats_total": len(bracket.heats) if bracket else 0,
            "app_check": {"teams": len(chosen.app_event_points), "mismatches": mismatches}
            if chosen.app_event_points
            else None,
            "standings": [
                {"team": t, "before": before[t], "event": so_far.get(t, 0.0), "total": totals[t]}
                for t in sorted(totals, key=lambda t: totals[t], reverse=True)
            ],
        }

    @app.get("/api/bracket")
    def bracket(
        season: str | None = None,
        event: str | None = None,
        prelock: bool = False,
        sims: int = 20_000,
        seed: int = 0,
    ) -> dict:
        loaded, chosen = load(season, event, prelock)
        if chosen.bracket is None:
            raise DataError(f"{chosen.event_id} has no heats.csv yet")
        draw = chosen.bracket
        model = score_model(data_dir, loaded, chosen, coin_flip=False)
        sim = simulate_event(
            draw.pending_heats(),
            draw.pending_byes(),
            loaded.surfers.genders,
            model.distributions,
            max_heat_score=loaded.settings.max_heat_score,
            sims=sims,
            rng=np.random.default_rng(seed),
            ratings=model.ratings,
        )
        outlooks = surfer_outlooks(draw, sim, chosen.points_so_far(), loaded.surfers.genders)
        known = event_tiers(loaded, chosen)
        genders: dict[str, dict] = {}
        for gender, rounds in draw.rounds.items():
            heats = [h for h in draw.heats if h.gender == gender]
            genders[gender] = {
                "rounds": rounds,
                "heats": [
                    {
                        "id": h.heat_id,
                        "round": h.round,
                        "complete": h.is_complete,
                        "winner": draw.finish_order[h.heat_id][0] if h.heat_id in draw.finish_order else None,
                        "feeds": sorted({s.feed.heat_id for s in h.slots if s.feed is not None}),
                        "slots": [
                            {
                                "surfer": draw.entrant(s),
                                "source": str(s.feed) if s.feed else None,
                                "feed": s.feed.heat_id if s.feed else None,
                                "score": s.score,
                            }
                            for s in h.slots
                        ],
                    }
                    for h in heats
                ],
            }
        surfers = {}
        for surfer, outlook in outlooks.items():
            entry = next(
                (h.round for h in draw.heats for s in h.slots if s.feed is None and s.surfer_id == surfer), None
            )
            pending = bool(outlook.heats) or any(
                surfer == e for h in draw.pending_heats() for e in h.entrants if isinstance(e, str)
            )
            surfers[surfer] = {
                "name": loaded.surfers.names[surfer],
                "gender": loaded.surfers.genders[surfer],
                "tier": known.tiers.get(surfer),
                "tier_guessed": surfer in known.guessed,
                "entry_round": entry,
                "byes": draw.byes.get(surfer, []),
                "rating": model.ratings.get(surfer, 0.0),
                "expected": outlook.expected_points,
                "win_event": outlook.win_event,
                "heats": outlook.heats,
                "alive": pending or outlook.win_event == 1.0,
            }
        return {"event": _event_info(chosen), "prelock": prelock, "genders": genders, "surfers": surfers}

    @app.post("/api/lineup/evaluate")
    def evaluate(request: LineupRequest) -> dict:
        loaded, chosen, plan = cached_plan(
            request.season, request.event, request.prelock, request.team, request.sims, request.seed
        )
        settings = loaded.settings
        tiers = plan.draw.tiers
        issues = []
        for gender, label in (("M", "Men"), ("W", "Women")):
            picked = request.lineup.get(gender, [])
            for tier in sorted({tiers[s] for s in tiers if loaded.surfers.genders[s] == gender}):
                count = sum(tiers.get(s) == tier for s in picked)
                if count != settings.picks_per_tier:
                    issues.append(f"{label} tier {tier}: {count} of {settings.picks_per_tier}")
            if picked and request.power.get(gender) not in picked:
                issues.append(f"{label}: choose a power surfer")
        weights = {
            s: settings.power_surfer_weight if s == request.power.get(g) else 1
            for g, picked in request.lineup.items()
            for s in picked
        }
        multiplier = chosen.config.multiplier
        expected = multiplier * sum(w * plan.expected.get(s, 0.0) for s, w in weights.items())
        chances = None
        if not issues and plan.base is not None:
            picks = {**plan.rival_picks, request.team: weights}
            chances = {
                str(place): chance_of_place(
                    plan.points, plan.surfers, plan.base, picks, request.team, place, multiplier
                )
                for place in range(1, PLACES_SHOWN + 1)
            }
        return {
            "expected_points": expected,
            "chances": chances,
            "issues": issues,
            "recommended": _lineup_json(plan.by_points, plan, loaded, multiplier),
            "unknown_rivals": plan.unknown_rivals,
            "chances_note": None
            if plan.base is not None
            else "Chances need the league totals before this event, which standings.csv doesn't hold.",
        }

    @app.get("/api/perfect-team")
    def perfect(season: str | None = None, event: str | None = None, team: str | None = None) -> dict:
        loaded, chosen = load(season, event)
        result = perfect_team(loaded, chosen)
        names, genders = loaded.surfers.names, loaded.surfers.genders
        weights = (chosen.picks or {}).get(team or "", {})
        power_weight = loaded.settings.power_surfer_weight
        tier_lists = {}
        for gender, picks in result.lineup.surfers.items():
            letters = sorted({t for s, t in result.tiers.tiers.items() if genders[s] == gender})
            tier_lists[gender] = [
                {
                    "tier": letter,
                    "surfers": [
                        {
                            "id": s,
                            "name": names[s],
                            "points": result.surfer_points.get(s, 0.0),
                            "perfect": s in picks,
                            "power": s == result.lineup.power[gender],
                            "mine": s in weights,
                            "my_power": weights.get(s) == power_weight,
                            "guessed": s in result.tiers.guessed,
                        }
                        for s in result.ranked_tier(gender, letter, genders)
                    ],
                }
                for letter in letters
            ]
        mine = None
        if team in result.team_totals and weights:
            mine = {
                "team": team,
                "points": result.team_totals[team],
                "shortfalls": [
                    {
                        "gender": row.gender,
                        "tier": row.tier,
                        "picked": [names[s] for s in row.picked],
                        "best": [names[s] for s in row.best],
                        "points_lost": row.points_lost,
                    }
                    for row in shortfalls(loaded, result, weights)
                ],
            }
        assert chosen.bracket is not None
        return {
            "event": _event_info(chosen),
            "heats_left": sum(not heat.is_complete for heat in chosen.bracket.heats),
            "multiplier": chosen.config.multiplier,
            "power_weight": power_weight,
            "tier_source": result.tiers.source,
            "guessed": sorted(names[s] for s in result.tiers.guessed),
            "guessed_picks": sorted(
                names[s] for picks in result.lineup.surfers.values() for s in picks if s in result.tiers.guessed
            ),
            "total": result.total,
            "genders": tier_lists,
            "teams": [
                {"team": t, "points": p, "share": p / result.total if result.total else 0.0}
                for t, p in sorted(result.team_totals.items(), key=lambda item: -item[1])
            ],
            "mine": mine,
        }

    @app.get("/api/ratings")
    def ratings(season: str | None = None, event: str | None = None, all_surfers: bool = False) -> dict:
        loaded, chosen = load(season, event)
        history = bracket_history(data_dir, loaded, chosen)
        settings = loaded.settings
        form = form_ratings(history, prior_heats=settings.rating_prior_heats, event_decay=settings.rating_event_decay)
        model = score_model(data_dir, loaded, chosen, coin_flip=True)
        if all_surfers or chosen.bracket is None:
            shown = form.keys() | chosen.adjustments.keys()
        else:
            shown = set(event_surfers(chosen.bracket.pending_heats(), chosen.bracket.pending_byes()))
        rows: list[dict[str, Any]] = []
        for surfer in shown:
            total = form.get(surfer, 0.0) + chosen.adjustments.get(surfer, 0.0)
            field = model.distributions.get(loaded.surfers.genders[surfer])
            rows.append(
                {
                    "id": surfer,
                    "name": loaded.surfers.names[surfer],
                    "gender": loaded.surfers.genders[surfer],
                    "form": form.get(surfer, 0.0),
                    "adjust": chosen.adjustments.get(surfer, 0.0),
                    "total": total,
                    "beats_average": chance_to_beat_average(field, total, settings.max_heat_score) if field else None,
                }
            )
        return {"surfers": sorted(rows, key=lambda r: r["total"], reverse=True)}

    @app.get("/api/best-case")
    def best_case(
        season: str | None = None,
        event: str | None = None,
        place: int = 1,
        team: str | None = None,
        max_heat_score: float | None = None,
    ) -> dict:
        loaded, chosen = load(season, event)
        if chosen.bracket is None or chosen.picks is None:
            raise DataError(f"{chosen.event_id} needs heats.csv and picks.json")
        cap = max_heat_score or loaded.settings.max_heat_score
        totals = loaded.current_totals(chosen)
        scenarios = {
            t: best_scenario(
                t,
                totals,
                chosen.picks,
                chosen.bracket.pending_heats(),
                chosen.bracket.pending_byes(),
                multiplier=chosen.config.multiplier,
                max_heat_score=cap,
                place=place,
            )
            for t in sorted(totals, key=lambda t: totals[t], reverse=True)
        }
        detail = None
        if team in scenarios:
            scenario = scenarios[team]
            detail = {
                "team": team,
                "margin": scenario.margin,
                "heats": [
                    {
                        "id": r.heat_id,
                        "finish": [
                            {"surfer": s, "name": loaded.surfers.names[s], "score": r.scores[s]} for s in r.finish
                        ],
                    }
                    for r in scenario.results
                ],
                "totals": [
                    {"team": t, "total": v}
                    for t, v in sorted(scenario.totals.items(), key=lambda item: item[1], reverse=True)
                ],
            }
        return {
            "max_heat_score": cap,
            "place": place,
            "rows": [
                {"team": t, "current": totals[t], "margin": s.margin, "verdict": _verdict(s.margin)}
                for t, s in scenarios.items()
            ],
            "scenario": detail,
        }

    @app.get("/api/season-forecast")
    def season_forecast(
        season: str | None = None, event: str | None = None, team: str | None = None, sims: int = 20_000
    ) -> dict:
        loaded, chosen = load(season, event)
        model = score_model(data_dir, loaded, chosen, coin_flip=False)
        league, draws = forecast_season(
            loaded,
            chosen,
            model.distributions,
            model.ratings,
            sims=sims,
            rng=np.random.default_rng(0),
            optimise_for=team,
        )
        now = loaded.current_totals(chosen)
        return {
            "draws": [
                {"event": d.event.event_id, "name": d.event.config.name, "generated": d.generated} for d in draws
            ],
            "rows": _place_rows(league, now),
        }

    @app.get("/api/stream/simulate")
    def stream_simulate(
        season: str | None = None,
        event: str | None = None,
        team: str | None = None,
        place: int = 1,
        sims: int = 40_000,
        batches: int = 20,
        seed: int = 0,
        coin_flip: bool = False,
    ) -> StreamingResponse:
        def events() -> Iterator[dict]:
            loaded, chosen = load(season, event)
            if chosen.bracket is None or chosen.picks is None:
                raise DataError(f"{chosen.event_id} needs heats.csv and picks.json")
            model = score_model(data_dir, loaded, chosen, coin_flip=coin_flip)
            heats, byes = chosen.bracket.pending_heats(), chosen.bracket.pending_byes()
            rng = np.random.default_rng(seed)
            current = loaded.current_totals(chosen)
            teams = list(current)

            def run(count: int, record_scores: bool = False):
                return simulate_event(
                    heats,
                    byes,
                    loaded.surfers.genders,
                    model.distributions,
                    max_heat_score=loaded.settings.max_heat_score,
                    sims=count,
                    rng=rng,
                    ratings=model.ratings,
                    record_scores=record_scores,
                )

            yield {"type": "start", "teams": teams, "current": current, "total": sims}
            sample = run(1, record_scores=True)
            assert sample.finish_scores is not None
            yield {
                "type": "sample",
                "heats": [
                    {
                        "id": h.heat_id,
                        "finish": [sample.surfers[i] for i in sample.finish[h.heat_id][0]],
                        "scores": [round(float(v), 2) for v in sample.finish_scores[h.heat_id][0]],
                    }
                    for h in heats
                ],
            }
            batch = max(1, sims // batches)
            counts = np.zeros((len(teams), len(teams)))
            sums = np.zeros(len(teams))
            leagues: list[LeagueSimulation] = []
            done = 0
            while done < sims:
                size = min(batch, sims - done)
                league = project_league(current, chosen.picks, chosen.config.multiplier, run(size))
                for i in range(len(teams)):
                    counts[i] += np.bincount(league.places[:, i] - 1, minlength=len(teams))
                sums += league.final_totals.sum(axis=0)
                leagues.append(league)
                done += size
                yield {
                    "type": "progress",
                    "done": done,
                    "total": sims,
                    "places": {t: (counts[i, :PLACES_SHOWN] / done).tolist() for i, t in enumerate(teams)},
                    "expected": {t: float(sums[i] / done) for i, t in enumerate(teams)},
                }
            merged = _merge(leagues)
            impacts = None
            if team in teams:
                impacts = [
                    {
                        "heat": impact.heat_id,
                        "swing": impact.swing,
                        "outcomes": [
                            {
                                "surfer": o.surfer,
                                "name": loaded.surfers.names[o.surfer],
                                "win_share": o.win_share,
                                "chance": o.target_chance,
                            }
                            for o in impact.outcomes
                        ],
                    }
                    for impact in heat_impacts(merged, team, place)[:8]
                ]
            yield {
                "type": "done",
                "rows": _place_rows(merged, current),
                "impacts": impacts,
                "team_chance": float(np.mean(merged.places[:, teams.index(team)] <= place)) if team in teams else None,
            }

        return _stream(events())

    @app.get("/api/stream/pick")
    def stream_pick(
        season: str | None = None,
        event: str | None = None,
        prelock: bool = False,
        team: str = "",
        place: int = 1,
        sims: int = 20_000,
        scenarios: int = 400,
        time_limit: float = 30.0,
        seed: int = 0,
    ) -> StreamingResponse:
        def events() -> Iterator[dict]:
            loaded, chosen, plan = cached_plan(season, event, prelock, team, sims, seed)
            multiplier = chosen.config.multiplier
            expected_lineup = _lineup_json(plan.by_points, plan, loaded, multiplier)
            yield {"type": "stage", "stage": "expected", "lineup": expected_lineup}
            chance = yield from _solve_with_ticks(
                lambda: best_chance(
                    loaded, chosen, plan, team, place=place, scenarios=scenarios, seed=seed + 1, time_limit=time_limit
                ),
                time_limit,
            )
            weights = chance.lineup.weights(loaded.settings.power_surfer_weight)
            yield {
                "type": "done",
                "lineup": _lineup_json(chance.lineup, plan, loaded, multiplier),
                "optimal": chance.proven_optimal,
                "chance": chance_of_place(
                    plan.points,
                    plan.surfers,
                    known_standings(plan, chosen),
                    {**plan.rival_picks, team: weights},
                    team,
                    place,
                    multiplier,
                ),
            }

        return _stream(events())

    @app.get("/api/stream/backtest")
    def stream_backtest(
        season: str | None = None,
        event: str | None = None,
        team: str = "",
        place: int = 1,
        sims: int = 20_000,
        scenarios: int = 400,
        time_limit: float = 30.0,
        seed: int = 0,
    ) -> StreamingResponse:
        def events() -> Iterator[dict]:
            loaded, chosen = load(season, event)
            pre_season, pre_event = pre_lock_view(loaded, chosen)
            assert chosen.bracket is not None
            yield {
                "type": "stage",
                "stage": "prelock",
                "hidden_heats": sum(h.is_complete for h in chosen.bracket.heats),
                "earlier_events": sum(e.bracket is not None for e in pre_season.events[:-1]),
            }
            plan = plan_lineups(
                data_dir,
                pre_season,
                pre_event,
                team,
                place=None,
                sims=sims,
                seed=seed,
                scenarios=scenarios,
                time_limit=time_limit,
                coin_flip=False,
            )
            multiplier = chosen.config.multiplier
            yield {
                "type": "stage",
                "stage": "expected",
                "lineup": _lineup_json(plan.by_points, plan, loaded, multiplier),
                "unknown_rivals": plan.unknown_rivals,
            }
            chance = yield from _solve_with_ticks(
                lambda: best_chance(
                    pre_season,
                    pre_event,
                    plan,
                    team,
                    place=place,
                    scenarios=scenarios,
                    seed=seed + 1,
                    time_limit=time_limit,
                ),
                time_limit,
            )
            yield {
                "type": "stage",
                "stage": "chance",
                "lineup": _lineup_json(chance.lineup, plan, loaded, multiplier),
                "optimal": chance.proven_optimal,
            }
            power = loaded.settings.power_surfer_weight
            lineups = {
                "Most expected points": plan.by_points.weights(power),
                "Best chance": chance.lineup.weights(power),
            }
            if chosen.picks and chosen.picks.get(team):
                lineups[f"{team}'s real picks"] = chosen.picks[team]
            for result in judge_lineups(
                data_dir, loaded, chosen, plan, lineups, team, place=place, sims=sims, seed=seed
            ):
                yield {
                    "type": "row",
                    "label": result.label,
                    "chance_vs_assumed": result.chance_vs_assumed,
                    "chance_vs_real": result.chance_vs_real,
                    "event_points": result.event_points,
                    "place_now": result.place_now,
                    "chance_from_here": result.chance_from_here,
                    "complete": chosen.is_complete,
                }
            yield {"type": "done"}

        return _stream(events())

    return app


def _solve_with_ticks(solve, time_limit: float):
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(solve)
        start = time.monotonic()
        while not future.done():
            yield {"type": "solve", "elapsed": time.monotonic() - start, "limit": time_limit}
            time.sleep(SOLVE_TICK_SECONDS)
        return future.result()


def _stream(events: Iterator[dict]) -> StreamingResponse:
    def body() -> Iterator[str]:
        try:
            for event in events:
                yield f"data: {json.dumps(event)}\n\n"
        except (DataError, ValueError) as error:
            yield f"data: {json.dumps({'type': 'error', 'message': str(error)})}\n\n"

    return StreamingResponse(body(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


def _event_info(event: Event) -> dict:
    return {
        "id": event.event_id,
        "name": event.config.name,
        "multiplier": event.config.multiplier,
        "wave": event.config.wave,
        "drawn": event.bracket is not None,
        "complete": event.is_complete,
        "has_picks": event.picks is not None,
        "has_field": bool(event.tiers),
    }


def _lineup_json(lineup: Lineup, plan: LineupPlan, season: Season, multiplier: float) -> dict:
    power = season.settings.power_surfer_weight
    weights = lineup.weights(power)
    return {
        "surfers": {
            gender: [
                {
                    "id": s,
                    "name": season.surfers.names[s],
                    "tier": plan.draw.tiers.get(s),
                    "expected": plan.expected.get(s, 0.0),
                    "power": s == lineup.power.get(gender),
                }
                for s in sorted(surfers, key=lambda s: (plan.draw.tiers.get(s, ""), -plan.expected.get(s, 0.0)))
            ]
            for gender, surfers in lineup.surfers.items()
        },
        "expected_points": multiplier * sum(w * plan.expected.get(s, 0.0) for s, w in weights.items()),
    }


def _merge(leagues: list[LeagueSimulation]) -> LeagueSimulation:
    totals = np.concatenate([league.final_totals for league in leagues])
    return LeagueSimulation(
        teams=leagues[0].teams,
        final_totals=totals,
        places=finishing_places(totals),
        heat_winners={
            heat: np.concatenate([league.heat_winners[heat] for league in leagues]) for heat in leagues[0].heat_winners
        },
    )


def _place_rows(league: LeagueSimulation, current: dict[str, float]) -> list[dict]:
    rows = []
    for i, team in enumerate(league.teams):
        places = [float(np.mean(league.places[:, i] == p)) for p in range(1, PLACES_SHOWN + 1)]
        rows.append(
            {
                "team": team,
                "current": current[team],
                "expected": float(np.mean(league.final_totals[:, i])),
                "places": places,
            }
        )
    return sorted(rows, key=lambda r: r["current"], reverse=True)


def _verdict(margin: float) -> str:
    if margin > TIE_TOLERANCE:
        return "possible"
    if margin >= -TIE_TOLERANCE:
        return "tie at best"
    return "eliminated"
