import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import uvicorn

from wsl_optimization.backtest import judge_lineups, pre_lock_view
from wsl_optimization.errors import DataError
from wsl_optimization.forecast import forecast_season
from wsl_optimization.perfect import POWER, perfect_team, shortfalls
from wsl_optimization.picks import Lineup
from wsl_optimization.planning import chance_of_place, known_standings, plan_lineups, score_model
from wsl_optimization.ratings import form_ratings
from wsl_optimization.scaffold import seeded_draw, write_event_files
from wsl_optimization.scenario import Scenario, best_scenario
from wsl_optimization.season import Event, Season, bracket_history, load_season
from wsl_optimization.simulate import (
    LeagueSimulation,
    ScoreDistribution,
    chance_to_beat_average,
    event_surfers,
    expected_totals,
    heat_impacts,
    place_probabilities,
    project_league,
    simulate_event,
)
from wsl_optimization.web.app import create_app

TIE_TOLERANCE = 0.005
DEFAULT_SIMS = 100_000
DEFAULT_PICK_SCENARIOS = 400
DEFAULT_TIME_LIMIT = 30.0
PLACES_SHOWN = 3
HEATS_SHOWN = 8
RATINGS_SHOWN = 10
GENDER_LABELS = {"M": "men", "W": "women"}


@dataclass(frozen=True)
class Context:
    data_dir: Path
    season: Season
    event_key: str | None

    @property
    def event(self) -> Event:
        return self.season.event(self.event_key)


def main(argv: list[str] | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        season = load_season(args.data, args.season)
        team = getattr(args, "team", None)
        if team is not None and team not in season.teams:
            parser.error(f"unknown team {team!r}; choose from {season.teams}")
        args.run(Context(args.data, season, args.event), args)
    except DataError as error:
        parser.exit(2, f"data error: {error}\n")


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data", type=Path, default=Path("data"), help="data directory (default: data)")
    common.add_argument("--season", help="season folder under --data (default: the latest)")
    common.add_argument("--event", help="event id or part of it (default: the latest event with a heats.csv)")

    sampling = argparse.ArgumentParser(add_help=False)
    sampling.add_argument("--sims", type=int, default=DEFAULT_SIMS, help=f"simulations (default: {DEFAULT_SIMS:,})")
    sampling.add_argument("--seed", type=int, default=0, help="random seed (default: 0)")
    sampling.add_argument("--coin-flip", action="store_true", help="ignore ratings; every heat is a coin flip")
    sampling.add_argument(
        "--scenarios",
        type=int,
        default=DEFAULT_PICK_SCENARIOS,
        help=f"scenarios the lineup optimiser plans against (default: {DEFAULT_PICK_SCENARIOS:,})",
    )
    sampling.add_argument(
        "--time-limit",
        type=float,
        default=DEFAULT_TIME_LIMIT,
        help=f"seconds the lineup optimiser may search (default: {DEFAULT_TIME_LIMIT:g})",
    )

    parser = argparse.ArgumentParser(description="Analyse how WSL heats decide a fantasy league.")
    commands = parser.add_subparsers(required=True, metavar="command")

    status = commands.add_parser("status", parents=[common], help="current standings and data checks")
    status.set_defaults(run=_run_status)

    best_case = commands.add_parser(
        "best-case", parents=[common], help="which teams can still reach a place, and the heat results each needs"
    )
    best_case.add_argument("--place", type=int, default=1, help="target finishing place (default: 1)")
    best_case.add_argument("--team", help="also print this team's best-case heat results")
    best_case.add_argument("--max-heat-score", type=float, help="highest score a surfer can post in one heat")
    best_case.set_defaults(run=_run_best_case)

    sim = commands.add_parser(
        "simulate", parents=[common, sampling], help="each team's chance of each place after this event"
    )
    sim.add_argument("--team", help="also show which heats move this team's chance of reaching --place")
    sim.add_argument("--place", type=int, default=1, help="target place for --team (default: 1)")
    sim.set_defaults(run=_run_simulation)

    ratings = commands.add_parser("ratings", parents=[common], help="surfer ratings used by the simulations")
    ratings.add_argument("--all", action="store_true", help="include surfers no longer in the event")
    ratings.set_defaults(run=_run_ratings)

    pick = commands.add_parser("pick", parents=[common, sampling], help="choose a lineup for an event")
    pick.add_argument("--team", help="your team (default: my_team in season.toml)")
    pick.add_argument(
        "--place", type=int, help="maximise the chance of finishing this place or better instead of expected points"
    )
    pick.set_defaults(run=_run_pick)

    backtest = commands.add_parser(
        "backtest",
        parents=[common, sampling],
        help="pick a lineup with only what was known at lock, then judge it against the real picks and results",
    )
    backtest.add_argument("--team", help="your team (default: my_team in season.toml)")
    backtest.add_argument("--place", type=int, default=1, help="target finishing place (default: 1)")
    backtest.set_defaults(run=_run_backtest)

    perfect = commands.add_parser(
        "perfect-team", parents=[common], help="the best lineup anyone could have picked, given the event's results"
    )
    perfect.add_argument("--team", help="show where this team fell short (default: my_team in season.toml)")
    perfect.set_defaults(run=_run_perfect_team)

    season = commands.add_parser(
        "season", parents=[common, sampling], help="each team's chance of each place at the end of the season"
    )
    season.add_argument("--team", help="assume this team picks the most-expected-points lineup in later events")
    season.set_defaults(run=_run_season)

    serve = commands.add_parser("serve", parents=[common], help="open the web app in your browser")
    serve.add_argument("--host", default="127.0.0.1", help="address to listen on (default: 127.0.0.1)")
    serve.add_argument("--port", type=int, default=8000, help="port to listen on (default: 8000)")
    serve.set_defaults(run=_run_serve)

    new_event = commands.add_parser(
        "new-event", parents=[common], help="write an event's heats.csv and field.csv from its format and rankings"
    )
    new_event.add_argument("event_id", help="event id from season.toml")
    new_event.set_defaults(run=_run_new_event)
    return parser


def _run_status(context: Context, args: argparse.Namespace) -> None:
    season, event = context.season, context.event
    _print_heading(context)
    bracket = event.bracket
    assert bracket is not None
    done = sum(heat.is_complete for heat in bracket.heats)
    print(f"Heats: {done} of {len(bracket.heats)} complete.")
    _print_app_check(event)

    before = season.standings_before_event(event)
    so_far = event.team_points_so_far()
    totals = season.current_totals(event)
    print(f"\n{'team':<18}{'before event':>14}{'this event':>12}{'total':>10}")
    for team in sorted(totals, key=lambda t: totals[t], reverse=True):
        print(f"{team:<18}{before[team]:>14.2f}{so_far.get(team, 0.0):>12.2f}{totals[team]:>10.2f}")


def _run_best_case(context: Context, args: argparse.Namespace) -> None:
    season, event = context.season, context.event
    bracket, weights = _require_bracket_and_picks(event)
    max_heat_score = args.max_heat_score or season.settings.max_heat_score
    totals = season.current_totals(event)
    scenarios = {
        team: best_scenario(
            team,
            totals,
            weights,
            bracket.pending_heats(),
            bracket.pending_byes(),
            multiplier=event.config.multiplier,
            max_heat_score=max_heat_score,
            place=args.place,
        )
        for team in _by_total(totals)
    }
    _print_heading(context)
    print(f"Can each team finish {_ordinal(args.place)}? Heat scores capped at {max_heat_score:.2f}.")
    print("Best case = lead over the closest team it must beat, in its best possible scenario.\n")
    print(f"{'team':<18}{'current':>10}{'best case':>12}  verdict")
    for team, scenario in scenarios.items():
        print(f"{team:<18}{totals[team]:>10.2f}{scenario.margin:>+12.2f}  {_verdict(scenario.margin)}")
    if args.team:
        _print_scenario(context, args.team, scenarios[args.team], args.place)


def _print_scenario(context: Context, team: str, scenario: Scenario, place: int) -> None:
    name = context.season.surfers.names
    print(f"\nBest case for {team} ({_verdict(scenario.margin)}, margin {scenario.margin:+.2f}):\n")
    for result in scenario.results:
        placed = "  ".join(f"{name[s]} {result.scores[s]:.2f}" for s in result.finish)
        print(f"  {result.heat_id:<9}{placed}")
    print(f"\nFinal standings in this scenario (target: {_ordinal(place)}):")
    for rank, (standing_team, total) in enumerate(sorted(scenario.totals.items(), key=lambda i: -i[1]), start=1):
        marker = "  <--" if standing_team == team else ""
        print(f"  {rank:>2}. {standing_team:<18}{total:>10.2f}{marker}")


def _run_simulation(context: Context, args: argparse.Namespace) -> None:
    season, event = context.season, context.event
    bracket, weights = _require_bracket_and_picks(event)
    distributions, ratings = _score_model(context, args.coin_flip)
    heats, byes = bracket.pending_heats(), bracket.pending_byes()
    event_sim = simulate_event(
        heats,
        byes,
        season.surfers.genders,
        distributions,
        max_heat_score=season.settings.max_heat_score,
        sims=args.sims,
        rng=np.random.default_rng(args.seed),
        ratings=ratings,
    )
    league = project_league(season.current_totals(event), weights, event.config.multiplier, event_sim)

    _print_heading(context)
    print(f"Simulated the {len(heats)} heats still to surf {args.sims:,} times (seed {args.seed}).")
    _print_score_model(context, distributions, ratings, event_surfers(heats, byes))
    _print_place_table(league, season.current_totals(event), "current")
    if args.team:
        _print_heat_impacts(context, league, args.team, args.place)


def _run_ratings(context: Context, args: argparse.Namespace) -> None:
    season, event = context.season, context.event
    distributions, _ = _score_model(context, coin_flip=True)
    form = form_ratings(
        bracket_history(context.data_dir, season, event),
        prior_heats=season.settings.rating_prior_heats,
        event_decay=season.settings.rating_event_decay,
    )
    assert event.bracket is not None
    shown = (
        form.keys() | event.adjustments.keys()
        if args.all
        else set(event_surfers(event.bracket.pending_heats(), event.bracket.pending_byes()))
    )
    _print_heading(context)
    print("Ratings are points above the field's average heat score: form from heat results, plus adjustments.\n")
    print(f"{'surfer':<24}{'form':>7}{'adjust':>8}{'total':>8}  beats an average surfer")
    totals = {s: form.get(s, 0.0) + event.adjustments.get(s, 0.0) for s in shown}
    for surfer in sorted(shown, key=lambda s: totals[s], reverse=True):
        field = distributions.get(season.surfers.genders[surfer])
        chance = chance_to_beat_average(field, totals[surfer], season.settings.max_heat_score) if field else None
        print(
            f"{season.surfers.names[surfer]:<24}{form.get(surfer, 0.0):>+7.2f}"
            f"{event.adjustments.get(surfer, 0.0):>+8.2f}{totals[surfer]:>+8.2f}  "
            f"{_percent(chance) if chance is not None else '-'}"
        )


def _run_pick(context: Context, args: argparse.Namespace) -> None:
    season, event = context.season, context.event
    team = _require_team(season, args.team)
    plan = _plan(context.data_dir, season, event, team, args, place=args.place)
    _print_heading(context)
    print(f"Draw: {'generated from the format and rankings' if plan.draw.generated else 'heats.csv'}.")
    _print_plan(context, plan, args)
    if plan.chance is None:
        return

    multiplier = event.config.multiplier
    print(f"\nChance of finishing {_ordinal(args.place)} or better, checked on the {args.sims:,} simulations:")
    _print_rival_assumption(plan)
    for label, lineup in (("most expected points", plan.by_points), ("best chance", plan.chance.lineup)):
        picks = {**plan.rival_picks, team: lineup.weights(season.settings.power_surfer_weight)}
        base = known_standings(plan, event)
        chance = chance_of_place(plan.points, plan.surfers, base, picks, team, args.place, multiplier)
        print(f"  {label:<22}{_percent(chance):>8}")


def _run_backtest(context: Context, args: argparse.Namespace) -> None:
    season, event = context.season, context.event
    team = _require_team(season, args.team)
    pre_season, pre_event = pre_lock_view(season, event)
    plan = _plan(context.data_dir, pre_season, pre_event, team, args, place=args.place)
    assert plan.chance is not None

    _print_heading(context)
    earlier = [e for e in pre_season.events[:-1] if e.bracket is not None]
    print(f"Backtest for {team}, using only what was known when teams locked:")
    print(
        f"standings before the event, the draw ({len(plan.draw.bracket.heats)} heats, results removed), tiers, "
        f"and heat results from {len(earlier)} earlier event{'s' if len(earlier) != 1 else ''}."
    )
    _print_rival_assumption(plan)
    _print_plan(context, plan, args)

    power_weight = season.settings.power_surfer_weight
    lineups = {
        "most expected points": plan.by_points.weights(power_weight),
        "best chance": plan.chance.lineup.weights(power_weight),
    }
    if event.picks and event.picks.get(team):
        lineups[f"{team}'s real picks"] = event.picks[team]
    results = judge_lineups(
        context.data_dir, season, event, plan, lineups, team, place=args.place, sims=args.sims, seed=args.seed
    )

    target = _ordinal(args.place) if args.place == 1 else f"top {args.place}"
    complete = event.bracket is not None and event.bracket.is_complete
    print("\nHindsight, using the real picks and results:")
    header = f"{'lineup':<24}{target + ' before':>13}{'vs real picks':>15}{'event pts':>11}"
    header += f"{'final place' if complete else 'place now':>12}" + ("" if complete else f"{target + ' from here':>16}")
    print(header)
    for result in results:
        real = _percent(result.chance_vs_real) if result.chance_vs_real is not None else "-"
        row = f"{result.label:<24}{_percent(result.chance_vs_assumed):>13}{real:>15}{result.event_points:>11.2f}"
        row += f"{_ordinal(result.place_now):>12}"
        if result.chance_from_here is not None:
            row += f"{_percent(result.chance_from_here):>16}"
        print(row)
    print(f"'{target} before' assumes the rivals' picks above; 'vs real picks' uses what they actually picked.")


def _plan(data_dir: Path, season: Season, event: Event, team: str, args: argparse.Namespace, *, place: int | None):
    try:
        return plan_lineups(
            data_dir,
            season,
            event,
            team,
            place=place,
            sims=args.sims,
            seed=args.seed,
            scenarios=args.scenarios,
            time_limit=args.time_limit,
            coin_flip=args.coin_flip,
        )
    except ValueError as error:
        raise SystemExit(str(error)) from error


def _run_perfect_team(context: Context, args: argparse.Namespace) -> None:
    season, event = context.season, context.event
    try:
        perfect = perfect_team(season, event)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    names = season.surfers.names
    _print_heading(context)
    assert event.bracket is not None
    left = sum(not heat.is_complete for heat in event.bracket.heats)
    if left:
        print(f"{left} heats are still to surf, so this is the perfect team so far.")
    source = {"field.csv": "field.csv", "rankings": "the ranking points before this event"}[perfect.tiers.source]
    print(f"Tiers come from {source}.")
    if perfect.tiers.guessed:
        print("Tiers marked ? are guesses: ranking points tie and the draw can't separate them.")

    for gender, picks in perfect.lineup.surfers.items():
        print(f"\n{GENDER_LABELS[gender].capitalize()}")
        for surfer in picks:
            tier = perfect.tiers.tiers[surfer] + ("?" if surfer in perfect.tiers.guessed else "")
            star = " *" if surfer == perfect.lineup.power[gender] else ""
            print(f"  {tier:<3}{names[surfer] + star:<30}{perfect.surfer_points.get(surfer, 0.0):>8.2f}")
    print(f"\nPerfect team: {perfect.total:.2f} event points (* power surfer, points doubled).")

    if not perfect.team_totals:
        print("No picks.json for this event, so there are no teams to compare.")
        return
    team = args.team or season.my_team
    if team in perfect.team_totals and event.picks is not None:
        mine = perfect.team_totals[team]
        print(f"\n{team} scored {mine:.2f}, {perfect.total - mine:.2f} short of perfect:")
        for row in shortfalls(season, perfect, event.picks[team]):
            if abs(row.points_lost) < TIE_TOLERANCE:
                continue
            label = f"{GENDER_LABELS[row.gender]} {'power surfer' if row.tier == POWER else 'tier ' + row.tier}"
            picked = ", ".join(names[s] for s in row.picked) or "nobody"
            best = ", ".join(names[s] for s in row.best)
            print(f"  {label:<20}{-row.points_lost:>9.2f}  picked {picked}; best was {best}")

    print(f"\n{'team':<18}{'event points':>14}{'of perfect':>12}")
    for name in sorted(perfect.team_totals, key=lambda t: perfect.team_totals[t], reverse=True):
        share = perfect.team_totals[name] / perfect.total if perfect.total else 0.0
        print(f"{name:<18}{perfect.team_totals[name]:>14.2f}{share:>12.0%}")


def _require_team(season: Season, team: str | None) -> str:
    team = team or season.my_team
    if team is None:
        raise SystemExit("this command needs --team (or my_team in season.toml)")
    return team


def _print_plan(context: Context, plan, args: argparse.Namespace) -> None:
    tiers = plan.draw.tiers
    print(f"\nMost expected points ({args.sims:,} simulations):")
    _print_lineup(context, plan.by_points, plan.expected, tiers)
    if plan.chance is None:
        return
    print(f"\nBest chance of finishing {_ordinal(args.place)} or better (planned on {args.scenarios:,} scenarios):")
    _print_lineup(context, plan.chance.lineup, plan.expected, tiers)
    if not plan.chance.proven_optimal:
        print(f"  (best lineup found in {args.time_limit:g}s; the solver didn't prove nothing better exists)")


def _print_rival_assumption(plan) -> None:
    print("Rivals are assumed to repeat their latest picks this season.")
    if plan.unknown_rivals:
        names = ", ".join(plan.unknown_rivals)
        print(f"No picks yet for {names}; they're assumed to pick the most-expected-points lineup.")


def _run_season(context: Context, args: argparse.Namespace) -> None:
    season, event = context.season, context.event
    distributions, ratings = _score_model(context, args.coin_flip)
    league, draws = forecast_season(
        season,
        event,
        distributions,
        ratings,
        sims=args.sims,
        rng=np.random.default_rng(args.seed),
        optimise_for=args.team,
    )
    _print_heading(context)
    print(f"Simulated the rest of {event.config.name} and {len(draws)} later events {args.sims:,} times.")
    for draw in draws:
        source = "generated from the format and rankings" if draw.generated else "from heats.csv"
        print(f"  {draw.event.config.name}: draw {source}")
    if draws:
        print("Rivals repeat their latest picks in later events", end="")
        print(f"; {args.team} picks the most-expected-points lineup." if args.team else ".")
    print()
    _print_place_table(league, season.current_totals(event), "now")


def _run_serve(context: Context, args: argparse.Namespace) -> None:
    print(f"WSL fantasy league app: http://{args.host}:{args.port}  (Ctrl+C to stop)")
    uvicorn.run(create_app(context.data_dir), host=args.host, port=args.port, log_level="warning")


def _run_new_event(context: Context, args: argparse.Namespace) -> None:
    season = context.season
    event = season.event(args.event_id)
    rows, tiers = seeded_draw(season, event)
    for path in write_event_files(season.root / "events" / event.event_id, rows, tiers):
        print(f"wrote {path}")


def _require_bracket_and_picks(event: Event):
    if event.bracket is None:
        raise SystemExit(f"{event.event_id} has no heats.csv yet")
    if event.picks is None:
        raise SystemExit(f"{event.event_id} has no picks.json yet")
    return event.bracket, event.picks


def _score_model(context: Context, coin_flip: bool) -> tuple[dict[str, ScoreDistribution], dict[str, float]]:
    model = score_model(context.data_dir, context.season, context.event, coin_flip=coin_flip)
    return model.distributions, model.ratings


def _print_heading(context: Context) -> None:
    event = context.event
    multiplier = event.config.multiplier
    print(f"{context.season.year} season, {event.config.name} ({event.event_id}), event points x{multiplier:g}")
    print()


def _print_app_check(event: Event) -> None:
    if not event.app_event_points:
        return
    computed = event.team_points_so_far()
    mismatches = {
        t: (computed.get(t, 0.0), shown)
        for t, shown in event.app_event_points.items()
        if abs(computed.get(t, 0.0) - shown) > TIE_TOLERANCE
    }
    if not mismatches:
        print(f"Event points match app_event_points.csv for all {len(event.app_event_points)} teams.")
        return
    print("WARNING: event points don't match app_event_points.csv:")
    for team, (mine, shown) in mismatches.items():
        print(f"  {team}: computed {mine:.2f}, app shows {shown:.2f}")


def _print_score_model(
    context: Context, distributions: dict[str, ScoreDistribution], ratings: dict[str, float], in_play: list[str]
) -> None:
    season = context.season
    fitted = ", ".join(
        f"{GENDER_LABELS.get(g, g)} mean {d.mean:.2f} sd {d.sd:.2f} "
        + (f"({d.sample_size} recent scores)" if d.sample_size else "(prior from season.toml)")
        for g, d in sorted(distributions.items())
    )
    print(f"Heat-score distributions: {fitted}.")
    rated = sorted(((s, ratings[s]) for s in in_play if ratings.get(s)), key=lambda item: -item[1])
    if not rated:
        print("Every surfer is rated equal, so each heat is a coin flip.\n")
        return
    print("Ratings (points above the field's average heat score):")
    for surfer, rating in rated[:RATINGS_SHOWN]:
        chance = chance_to_beat_average(
            distributions[season.surfers.genders[surfer]], rating, season.settings.max_heat_score
        )
        print(f"  {season.surfers.names[surfer]:<22}{rating:>+6.2f}  beats an average surfer {_percent(chance)}")
    if len(rated) > RATINGS_SHOWN:
        print(f"  ...and {len(rated) - RATINGS_SHOWN} more (see the ratings command)")
    print()


def _print_place_table(league: LeagueSimulation, current: dict[str, float], current_label: str) -> None:
    probabilities = place_probabilities(league, PLACES_SHOWN)
    expected = expected_totals(league)
    place_headers = "".join(f"{_ordinal(p):>9}" for p in range(1, PLACES_SHOWN + 1))
    print(f"{'team':<18}{current_label:>10}{'expected':>10}{place_headers}{'top ' + str(PLACES_SHOWN):>9}")
    for team in _by_total(current):
        chances = probabilities[team]
        cells = "".join(f"{_percent(p):>9}" for p in chances)
        print(f"{team:<18}{current[team]:>10.2f}{expected[team]:>10.2f}{cells}{_percent(sum(chances)):>9}")


def _print_heat_impacts(context: Context, league: LeagueSimulation, team: str, place: int) -> None:
    names = context.season.surfers.names
    target = "1st" if place == 1 else f"{_ordinal(place)} or better"
    chance = float((league.places[:, league.teams.index(team)] <= place).mean())
    print(f"\n{team} finishes {target} in {_percent(chance)} of simulations.")
    impacts = heat_impacts(league, team, place)
    print(f"Most decisive heats ({min(HEATS_SHOWN, len(impacts))} of {len(impacts)}), with that chance by winner:")
    for impact in impacts[:HEATS_SHOWN]:
        print(f"\n  {impact.heat_id} (swing {impact.swing:.1%})")
        for outcome in impact.outcomes:
            print(
                f"    {names[outcome.surfer]:<22} wins {_percent(outcome.win_share):>6}"
                f"  ->  {_percent(outcome.target_chance):>6}"
            )


def _print_lineup(context: Context, lineup: Lineup, expected: dict[str, float], tiers: dict[str, str]) -> None:
    names = context.season.surfers.names
    for gender, surfers in lineup.surfers.items():
        cells = []
        for surfer in sorted(surfers, key=lambda s: (tiers[s], -expected.get(s, 0.0))):
            power = " (power)" if surfer == lineup.power[gender] else ""
            cells.append(f"{tiers[surfer]}: {names[surfer]}{power} {expected.get(surfer, 0.0):.1f}")
        print(f"  {GENDER_LABELS.get(gender, gender):<6} " + " | ".join(cells))


def _by_total(totals: dict[str, float]) -> list[str]:
    return sorted(totals, key=lambda team: totals[team], reverse=True)


def _percent(p: float) -> str:
    if 0 < p < 0.0005:
        return "<0.1%"
    if 0.9995 < p < 1:
        return ">99.9%"
    return f"{p:.1%}"


def _verdict(margin: float) -> str:
    if margin > TIE_TOLERANCE:
        return "possible"
    if margin >= -TIE_TOLERANCE:
        return "tie at best"
    return "eliminated"


def _ordinal(n: int) -> str:
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"
