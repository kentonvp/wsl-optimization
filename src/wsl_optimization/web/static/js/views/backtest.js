import { stream } from "../api.js";
import { RING_LENGTH, countUp, el, ordinal, percent, points, ringSvg, sleep, tierBadge } from "../ui.js";

export async function render(root, state) {
  const event = state.eventInfo();
  const placeSelect = el("select", {}, [1, 2, 3].map((p) => el("option", { value: p }, ordinal(p))));
  const limitSelect = el(
    "select",
    {},
    [10, 30, 60].map((s) => el("option", { value: s, selected: s === 30 }, `${s} seconds`)),
  );
  const runButton = el("button", { class: "primary" }, "Run backtest");
  const timeline = el("div", { class: "timeline" });

  root.append(
    el(
      "div",
      { class: "card" },
      el("h2", {}, `Backtest ${event.name} for ${state.team}`),
      el(
        "p",
        { class: "note" },
        "Picks a lineup using only what was known when teams locked, then judges it against the real picks and results.",
      ),
      el(
        "div",
        { class: "controls", style: "margin:12px 0 0" },
        el("label", {}, "Target place", placeSelect),
        el("label", {}, "Search time", limitSelect),
        runButton,
      ),
    ),
    timeline,
  );

  runButton.addEventListener("click", () => {
    runButton.disabled = true;
    timeline.replaceChildren();
    run(state, timeline, Number(placeSelect.value), Number(limitSelect.value))
      .catch((error) => timeline.append(el("div", { class: "card" }, el("p", { class: "error" }, error.message))))
      .finally(() => (runButton.disabled = false));
  });
}

async function run(state, timeline, place, timeLimit) {
  const show = (node) => {
    timeline.append(node);
    requestAnimationFrame(() => requestAnimationFrame(() => node.classList.add("show")));
    return node;
  };
  let solveStage = null;
  let solveFill = null;
  let solveLabel = null;
  let table = null;
  let rowIndex = 0;
  const pending = [];

  await stream(
    "/api/stream/backtest",
    { season: state.season, event: state.event, team: state.team, place, time_limit: timeLimit },
    (message) => {
      if (message.type === "stage" && message.stage === "prelock") {
        const grid = el("div", { class: "hidden-grid" });
        for (let i = 0; i < message.hidden_heats; i += 1) grid.append(el("span"));
        show(
          el(
            "div",
            { class: "card stage" },
            el("h2", {}, "1. Back to the moment teams locked"),
            el(
              "p",
              { class: "note" },
              `Hiding ${message.hidden_heats} surfed heats and every pick, keeping heat results from ${message.earlier_events} earlier events.`,
            ),
            grid,
          ),
        );
        pending.push(
          (async () => {
            for (const square of grid.children) {
              square.classList.add("gone");
              await sleep(18);
            }
          })(),
        );
      }
      if (message.type === "stage" && message.stage === "expected") {
        show(lineupStage("2. Most expected points", message.lineup, message.unknown_rivals));
        solveFill = document.createElementNS("http://www.w3.org/2000/svg", "circle");
        solveLabel = el("div", { class: "pulse" }, `Searching for the lineup that finishes ${ordinal(place)} most often…`);
        solveStage = show(
          el(
            "div",
            { class: "card stage" },
            el("h2", {}, "3. Search for the best chance"),
            el("div", { class: "ring-wrap" }, ringSvg(solveFill), solveLabel),
          ),
        );
      }
      if (message.type === "solve" && solveFill) {
        solveFill.style.strokeDashoffset = String(RING_LENGTH * (1 - Math.min(1, message.elapsed / message.limit)));
        solveLabel.textContent = `Searching lineups… ${Math.round(message.elapsed)}s of ${message.limit}s`;
      }
      if (message.type === "stage" && message.stage === "chance") {
        solveFill.style.strokeDashoffset = "0";
        solveLabel.classList.remove("pulse");
        solveLabel.textContent = message.optimal ? "Search complete: proven best." : "Search stopped at the time limit with the best lineup found.";
        show(lineupStage("4. Best chance lineup", message.lineup));
        table = el(
          "tbody",
          {},
        );
        show(
          el(
            "div",
            { class: "card stage" },
            el("h2", {}, "5. Hindsight, using the real picks and results"),
            el(
              "table",
              { class: "data" },
              el(
                "thead",
                {},
                el(
                  "tr",
                  {},
                  el("th", {}, "Lineup"),
                  el("th", { class: "num" }, `${ordinal(place)} before (assumed rivals)`),
                  el("th", { class: "num" }, `${ordinal(place)} before (real rivals)`),
                  el("th", { class: "num" }, "Event points"),
                  el("th", { class: "num" }, "Place"),
                  el("th", { class: "num" }, `${ordinal(place)} from here`),
                ),
              ),
              table,
            ),
            el(
              "p",
              { class: "note" },
              "“Before” columns are chances computed before the event; the rest come from the real results so far.",
            ),
          ),
        );
        solveStage = null;
      }
      if (message.type === "row") {
        const pointsCell = el("td", { class: "num" }, "0.00");
        const row = el(
          "tr",
          { class: "appear", style: `animation-delay:${rowIndex * 0.35}s` },
          el("td", {}, message.label),
          el("td", { class: "num" }, percent(message.chance_vs_assumed)),
          el("td", { class: "num" }, percent(message.chance_vs_real)),
          pointsCell,
          el("td", { class: "num" }, ordinal(message.place_now)),
          el("td", { class: "num" }, message.chance_from_here === null ? "–" : percent(message.chance_from_here)),
        );
        const delay = rowIndex * 350;
        rowIndex += 1;
        table.append(row);
        setTimeout(() => countUp(pointsCell, message.event_points, { duration: 900 }), delay);
      }
    },
  );
  await Promise.all(pending);
}

function lineupStage(title, lineup, unknownRivals = []) {
  return el(
    "div",
    { class: "card stage" },
    el("h2", {}, `${title}: ${points(lineup.expected_points)} expected event points`),
    el(
      "div",
      { class: "lineup-mini" },
      Object.entries(lineup.surfers).flatMap(([, surfers]) =>
        surfers.map((s) =>
          el(
            "div",
            { class: "who" },
            tierBadge(s.tier),
            el("span", {}, `${s.name}${s.power ? " ★" : ""}`),
            el("span", { class: "muted" }, points(s.expected, 1)),
          ),
        ),
      ),
    ),
    unknownRivals.length
      ? el("p", { class: "note" }, `No earlier picks for ${unknownRivals.length} rivals, so they're assumed to take this lineup.`)
      : null,
  );
}
