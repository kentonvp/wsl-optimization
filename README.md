# WSL Fantasy League Analysis

Tools for our private WSL Fantasy league: who can still win, how likely each finish is, and which surfers to pick. They work for any event and carry over from season to season.

## Commands

```bash
uv run wsl-optimization serve                               # the web app, at http://127.0.0.1:8000
uv run wsl-optimization status                              # standings now, and a check against the app
uv run wsl-optimization simulate --team itszen --place 2    # each team's chances, and which heats matter
uv run wsl-optimization best-case --team itszen             # can each team still win, and how
uv run wsl-optimization ratings                             # surfer form ratings the simulations use
uv run wsl-optimization pick --team itszen --place 1        # choose a lineup for an event
uv run wsl-optimization backtest --event pipe --team itszen # what pick would have chosen, judged in hindsight
uv run wsl-optimization perfect-team --event fiji           # the best lineup anyone could have picked
uv run wsl-optimization season --team itszen                # chances at the end of the season
uv run wsl-optimization new-event 01-pipeline               # write an event's draw from its format and rankings
```

Every command takes `--season 2027` and `--event bells` (any unique part of an event id). The defaults are the latest season and the latest event with a `heats.csv`. Run `uv run wsl-optimization <command> --help` for each command's options.

## Web app

`uv run wsl-optimization serve` starts a local web app with every command, reading the same `data/` folder; pick the season, event and your team at the top. Pages:

- **Standings**: totals before the event and so far, and whether the event points match the app.
- **Team builder**: the full bracket, including the later rounds top seeds skip into, so you can see every surfer's path.
  - Each surfer shows their tier, expected fantasy points and chance of winning the event.
  - Hovering a surfer lights up every heat they could surf, with their chance of reaching it.
  - Click surfers in the bracket or the field table to build a team. It enforces the tier limits, lets you star a power surfer, and shows your expected points and chance of finishing 1st to 3rd as you go.
  - **Most expected points** fills in the recommended lineup. **Find best chance to win** runs the search, with a progress ring.
  - **Show the draw as it was before teams locked** hides results and picks, so you can rehearse on a past event.
- **Chances**: one simulated run plays through the heats still to surf, heat by heat, while the chance of each finish settles as batches of simulations arrive. Then it lists the heats that move your team's chance most.
- **Best case**, **Ratings**, **Season**: the `best-case`, `ratings` and `season` commands.
- **Perfect team**: the `perfect-team` command. A team sheet of the six men and six women who would have scored the most, with the power surfers and each pick's event points. Below it: where your team lost points (by tier and by power surfer), every surfer ranked within their tier, and every team's score as a share of perfect.
- **Backtest**: the `backtest` command, animated stage by stage. Results are removed, the expected-points lineup is chosen, the best-chance search runs on a progress ring, and the hindsight rows appear one at a time.

## How fantasy scoring works

Each team picks 6 men and 6 women, 2 from each of Tiers A, B and C, and one power surfer per gender. A surfer's fantasy points are their heat scores. A surfer seeded past a round gets that round's highest heat score instead. The power surfer counts double, and some events multiply every point: Pipe Masters is x1.5.

## Data layout

```
data/
  surfers.csv                     surfer_id,name,gender (M or W), shared by every season
  2026/
    season.toml                   events, multipliers, tiers and model settings
    standings.csv                 team,points: totals before the event named by standings_before
    rankings.csv                  surfer_id,rank (rank within gender); optional, seeds generated draws
    ranking_points.csv            surfer_id,event_id,points: each surfer's CT ranking points per event; gives tiers
    formats/<name>.csv            a draw template; optional, used by new-event and season forecasts
    events/12-pipe-masters/
      heats.csv                   the draw and results (see below)
      picks.json                  every team's lineup, once teams lock
      field.csv                   surfer_id,tier; optional when ranking_points.csv covers the events before
      earlier_round_scores.csv    surfer_id,round,score for rounds you didn't enter in heats.csv
      rating_adjustments.csv      surfer_id,points added to a surfer's form rating
      app_event_points.csv        team,event_points as the app shows them, to check the data against
```

Only `heats.csv` and, once teams lock, `picks.json` are needed for an event; the rest are optional. Standings carry forward: each event's points come from its picks and heats, so `standings.csv` is only needed once per season.

`season.toml` lists the events in order:

```toml
year = 2027
standings_before = "01-pipeline"      # the event standings.csv is the start of
my_team = "itszen"                    # optional default for pick

[picks]
per_tier = 2
tiers = { M = [8, 20, 8], W = [8, 8, 8] }

[[events]]
id = "01-pipeline"
name = "Lexus Pipe Pro"
format = "ct"                         # formats/ct.csv, for generated draws

[[events]]
id = "12-pipe-masters"
name = "Lexus Pipe Masters"
multiplier = 1.5
wave = "mostly-left"                  # right, mostly-right, both, mostly-left or left
format = "ct"
tiers = { M = [8, 20, 8], W = [8, 8, 8] }   # overrides [picks] tiers for this event
```

`[score_model]` and `[ratings]` tune the models:

```toml
[score_model]
min_recent_scores = 12                                         # recent heat scores to fit each gender's score levels to
prior = { M = { mean = 12.0, sd = 4.0 }, W = { mean = 10.0, sd = 3.5 } }   # used when there are fewer than that

[ratings]
prior_heats = 6        # how strongly form ratings are pulled toward zero
event_decay = 0.8      # weight of each older event in form ratings

[rankings]
counted_results = 9                     # only each surfer's best results count toward the ranking
replacements = ["matthew-mcgillivray"]  # injury replacements, always in the last tier
```

The `prior` is optional, but without it a season's first event, or a backtest of one, has no score levels to simulate with.

### picks.json

One entry per team, with the six men and six women it picked and the power surfer for each:

```json
{
  "itszen": {
    "men": {"surfers": ["gabriel-medina", "italo-ferreira", "jack-robinson", "kauli-vaast", "eli-hanneman", "matthew-mcgillivray"], "power": "gabriel-medina"},
    "women": {"surfers": ["caitlin-simmers", "molly-picklum", "isabella-nichols", "yolanda-hopkins", "brisa-hennessy", "stephanie-gilmore"], "power": "caitlin-simmers"}
  },
  "Lakers": {"men": null, "women": null}
}
```

Use `null` for a side a team didn't pick; a team left out of the file scored nothing that event. The loader checks every team is in `standings.csv`, each side has six distinct surfers, the power surfer is on the team, and every surfer is the right gender.

### heats.csv

One row per surfer slot. A heat can have any number of slots.

```csv
heat_id,round,surfer_id,source,score
M-R1-H1,R1,eli-hanneman,,2.84
M-R1-H1,R1,jake-marshall,,8.10
M-R2-H1,R2,barron-mamiya,,12.34
M-R2-H1,R2,jake-marshall,1st:M-R1-H1,7.90
M-R3-H1,R3,,1st:M-R2-H1,
```

- `surfer_id` is blank until you know who surfs the slot. `source` says where the slot's surfer comes from, `1st:<heat>`, `2nd:<heat>` and so on; leave it blank for a seeded surfer.
- `score` is blank until the heat is surfed. Enter the score the app credits: 0 for a withdrawal, the best wave alone after interference. The rules promise 10.00 for a walkover win, but at the 2026 Pipe Masters the app credited 0.00, so check the team pages.
- A heat nobody surfed, like a walkover, is entered with 0.00 for each surfer and a `place` column saying who advanced. Heats where every score is 0 are left out of ratings and score levels.
- A heat must come after the heats that feed it. Rounds run in the order they first appear.
- A surfer seeded into a later round gets each skipped round's top score automatically.
- If tied scores decide who advances, add a `place` column and fill in every surfer's finishing place.

The loader rejects anything inconsistent, for example a slot naming a surfer who didn't finish in the place it claims.

## A season, event by event

1. **Draw published:** type the draw into `events/<id>/heats.csv`, or run `new-event <id>` to write it, plus `field.csv`, from the event's format and `rankings.csv`. Fix any wildcards or withdrawals by hand.
2. **Before teams lock:** `pick --team <you>` suggests a lineup. Add `--place 1` to maximise your chance of finishing first rather than your expected points.
3. **Teams lock:** enter everyone's lineups in `picks.json`.
4. **During the event:** fill in scores as heats finish, then run `status`, `simulate` and `best-case`. Put the app's event points in `app_event_points.csv` to confirm the data matches.
5. **New season:** create `data/<year>/` with `season.toml`, `standings.csv` (usually all zeros) and the events. Ratings and score distributions carry on from the previous season's heats.

`data/2026` holds the whole 2026 Championship Tour: full brackets for events 1–11 and the Pipe Masters as surfed so far, every team's Pipe picks, and every surfer's ranking points for events 1–11 (from the WSL rankings page). The Bells women's bracket isn't recorded.

Results come from the WSL site and the app by hand, or from screenshots. WSL's terms of use (section 7(B)) prohibit automated scraping of its site, so this project doesn't fetch data from it.

### Tiers

An event's `field.csv` gives each surfer's tier. Without one, tiers come from `ranking_points.csv`: each surfer's best `counted_results` results from the events before this one, ranked, then cut by the event's tier sizes. Wildcards (surfers with no ranking points) and `replacements` go in the last tier. A ranked surfer who isn't in the draw still holds their place, so their tier has one fewer option, as in the app.

Where ranking points tie across a tier boundary, the draw breaks the tie: seeds who enter in a later round, or who face an earlier heat's winner, are ranked higher, and in a heat of two seeds the higher-ranked one is the upper seed. The draw is used for this only when it agrees with the ranking everywhere else. Ties it can't break are marked as guesses (`?` in the web app).

For 2026 this reproduces all 60 tiers recorded for Pipe. Events 6–11 have no guessed tiers and El Salvador has 3. Events 2–4 have 10–14 each: their draws were seeded by last season's ranking, so they can't break ties. The Bells has no earlier results, so its tiers are almost all guesses: add its `field.csv` for exact tiers.

## How the models work

**Simulation** (`simulate`, `pick`, `backtest`, `season`). Each simulation plays out every heat still to surf. A surfer's heat score is drawn from a beta distribution on 0–20, fitted per gender to the most recent completed heats, at least `min_recent_scores` of them, reaching back into earlier events and seasons when needed. With fewer than that, the `prior` from `season.toml` is used instead. The highest score finishes first, and so on down. Each surfer's distribution is shifted by their rating, and `--coin-flip` turns ratings off.

**Ratings** (`ratings`). A surfer's form rating is their average margin over their round's average heat score. Older events count for less (`event_decay` per event), and the average is shrunk toward zero by `prior_heats` imaginary average heats, so a single big score doesn't dominate. `rating_adjustments.csv` adds your own view, for example +1 for a Pipe specialist. A rating of +1 beats an average surfer about 57% of the time and +2 about 64%; `ratings` shows the exact figure for each surfer.

**Best case** (`best-case`). For each team, a mixed-integer program (solved with HiGHS) picks every remaining heat's finishing order and scores to maximise the team's smallest lead over the rivals it must finish ahead of. A positive result means the place is still reachable; a negative one means the team falls short by that many points even if everything goes its way. Heats that don't change the result get arbitrary scores, such as `0.00 0.00`. Lower `--max-heat-score` to see whether a path depends on near-perfect heats.

**Picks** (`pick`).
- The default lineup takes the two surfers with the most expected points in each tier, and makes the gender's top scorer the power surfer.
- With `--place`, a mixed-integer program chooses the lineup that reaches that place in the most of `--scenarios` simulated events. Rivals repeat their latest picks this season. Rivals with no picks yet are assumed to take the default lineup, so the optimizer looks for surfers that set you apart.
- Both lineups are then checked on a fresh set of simulations. The search stops after `--time-limit` seconds with the best lineup found so far.

**Backtest** (`backtest`). Runs `pick --place` on a past or in-progress event using only what was known when teams locked:
- the standings before the event,
- the draw with every result removed (only seeded surfers stay in their slots),
- the tiers,
- heat results from earlier events.

The event's own picks, results, rating adjustments and app points stay out of it, and so do later events. Only after both lineups are chosen does it judge them, alongside the team's real picks:
- the chance of the target place before the event, against the assumed rival picks and against the rivals' real picks;
- the event points each lineup actually scored;
- where the team would stand now;
- for an event still running, the chance of the target place from here.

It refuses an event whose `heats.csv` starts mid-draw, because then surfers who had already advanced would appear as seeds.

**Perfect team** (`perfect-team`). Picks the legal lineup (two per tier, one power surfer per gender) that scores the most from the event's real results so far, including bye credit. It also breaks down where a team's real picks fell short: tier by tier, and by the choice of power surfer.

**Season** (`season`). Plays out the rest of the current event and every later event in `season.toml`. Later events use their `heats.csv` if they have one, and otherwise a draw generated from the format and rankings. Rivals repeat their latest picks. The team given with `--team` takes the default lineup in each later event.

## Development

```bash
uv run pytest            # tests, including a check that data/2026 matches the app's event points
uv run ruff check .      # lint
uv run ruff format .     # format
uv run ty check          # type check
```
